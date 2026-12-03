import base64
import hashlib
import io
import mimetypes
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Literal

from bs4 import BeautifulSoup
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, field_validator

from app.media.probe import MediaProbeError, probe_media
from app.studio.reel_timeline import _atomic_file
from app.studio.sources import MAX_IMAGE_PIXELS

AssetCategory = Literal["person", "product", "place", "prop", "look", "footage", "graphic"]
DerivativeKind = Literal["original", "thumb", "preview", "proxy"]

ASSET_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,78}$")
SAFE_VERSION_PATTERN = re.compile(r"^v\d{1,6}$")
HEX_COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_MAX_ASSET_BYTES = 50 * 1024 * 1024
MAX_PROJECT_ASSET_BYTES = 512 * 1024 * 1024
MAX_PROJECT_ASSET_VERSIONS = 120
MAX_FOOTAGE_SECONDS = 180.0
MAX_FOOTAGE_DIMENSION = 3840
MAX_INLINE_BYTES = 4 * 1024 * 1024

IMAGE_EXTENSIONS = {
    ".png": ("PNG", "image/png"),
    ".jpg": ("JPEG", "image/jpeg"),
    ".jpeg": ("JPEG", "image/jpeg"),
    ".webp": ("WEBP", "image/webp"),
}
VIDEO_EXTENSIONS = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}


class LookSettings(BaseModel):
    look_id: str = Field(default="", max_length=80)
    name: str = Field(default="Studio neutral", max_length=120)
    font: Literal["original", "sans", "serif", "mono"] = "original"
    exposure: float = Field(default=1.0, ge=0.4, le=1.8)
    contrast: float = Field(default=1.0, ge=0.5, le=1.8)
    saturation: float = Field(default=1.0, ge=0.0, le=2.0)
    temperature: float = Field(default=0.0, ge=-1.0, le=1.0)
    accent: str = Field(default="", max_length=24)
    background: str = Field(default="", max_length=24)

    @field_validator("accent", "background")
    @classmethod
    def valid_optional_hex(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and not HEX_COLOR_PATTERN.fullmatch(cleaned):
            raise ValueError("Look color overrides must be 6-digit hex colors.")
        return cleaned

    def is_identity(self) -> bool:
        return (
            self.font == "original"
            and abs(self.exposure - 1.0) < 1e-4
            and abs(self.contrast - 1.0) < 1e-4
            and abs(self.saturation - 1.0) < 1e-4
            and abs(self.temperature) < 1e-4
            and not self.accent
            and not self.background
        )


def look_css_filter(look: LookSettings | None) -> str:
    if look is None or look.is_identity():
        return "none"
    parts = []
    if abs(look.exposure - 1.0) >= 1e-3:
        parts.append(f"brightness({look.exposure:.3f})")
    if abs(look.contrast - 1.0) >= 1e-3:
        parts.append(f"contrast({look.contrast:.3f})")
    if abs(look.saturation - 1.0) >= 1e-3:
        parts.append(f"saturate({look.saturation:.3f})")
    return " ".join(parts) if parts else "none"


class AssetDerivative(BaseModel):
    kind: DerivativeKind
    relative_path: str
    media_type: str
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None
    byte_size: int = 0


class AssetVersion(BaseModel):
    version: str = Field(pattern=r"^v\d{1,6}$")
    created_at: float = Field(default_factory=time.time)
    note: str = Field(default="", max_length=300)
    original: AssetDerivative
    derivatives: list[AssetDerivative] = Field(default_factory=list)
    look: LookSettings | None = None
    sha256: str = ""


class ProjectAsset(BaseModel):
    asset_id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    category: AssetCategory
    tags: list[str] = Field(default_factory=list, max_length=12)
    latest_version: str = "v1"
    versions: list[AssetVersion] = Field(min_length=1)

    def version_record(self, version: str | None = None) -> AssetVersion:
        target = version or self.latest_version
        for item in self.versions:
            if item.version == target:
                return item
        raise LookupError(f"Version {target} not found for asset {self.asset_id}.")


class AssetLibrary(BaseModel):
    version: Literal[1] = 1
    assets: list[ProjectAsset] = Field(default_factory=list)

    def get(self, asset_id: str) -> ProjectAsset | None:
        return next((item for item in self.assets if item.asset_id == asset_id), None)

    def check_capacity(self, additional_bytes: int) -> None:
        versions = [version for asset in self.assets for version in asset.versions]
        used = sum(version.original.byte_size + sum(item.byte_size for item in version.derivatives) for version in versions)
        if len(versions) >= MAX_PROJECT_ASSET_VERSIONS or used + additional_bytes > MAX_PROJECT_ASSET_BYTES:
            raise ValueError("This project has reached its asset storage limit.")


def asset_library_path(directory: Path) -> Path:
    return directory / "asset-library.json"


def load_asset_library(directory: Path) -> AssetLibrary:
    path = asset_library_path(directory)
    if path.is_file():
        return AssetLibrary.model_validate_json(path.read_text(encoding="utf-8"))
    return AssetLibrary()


def save_asset_library(directory: Path, library: AssetLibrary) -> None:
    _atomic_file(asset_library_path(directory), lambda pending: pending.write_text(library.model_dump_json(indent=2), encoding="utf-8"))


def _slug_asset_id(name: str, existing_id: str | None = None) -> str:
    if existing_id:
        cleaned = existing_id.strip().lower()
        if not ASSET_ID_PATTERN.fullmatch(cleaned):
            raise ValueError("Invalid asset ID format.")
        return cleaned
    stem = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:36] or "item"
    return f"asset-{stem}-{uuid.uuid4().hex[:6]}"


def _next_version_name(existing: ProjectAsset | None) -> str:
    if existing is None or not existing.versions:
        return "v1"
    nums = [int(item.version[1:]) for item in existing.versions if SAFE_VERSION_PATTERN.fullmatch(item.version)]
    return f"v{max(nums, default=0) + 1}"


def _clean_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    out: list[str] = []
    for raw in tags:
        cleaned = re.sub(r"[^a-z0-9_-]+", "-", raw.strip().lower()).strip("-")[:32]
        if cleaned and cleaned not in out:
            out.append(cleaned)
        if len(out) >= 12:
            break
    return out


def _sanitize_svg(content: bytes) -> bytes:
    if len(content) > 2 * 1024 * 1024:
        raise ValueError("SVG graphic exceeds the 2 MB limit.")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("SVG graphic must be valid UTF-8.") from error
    soup = BeautifulSoup(text, "html.parser")
    svg = soup.find("svg")
    if svg is None:
        raise ValueError("Graphic file does not contain an <svg> element.")
    for dangerous in svg.find_all(["script", "foreignobject", "iframe", "object", "embed"]):
        dangerous.decompose()
    lower_raw = text.lower()
    if "<script" in lower_raw or "javascript:" in lower_raw:
        raise ValueError("SVG graphics cannot contain scripts or executable URLs.")
    for tag in [svg, *svg.find_all(True)]:
        for attr in list(tag.attrs):
            val = str(tag.attrs[attr])
            if attr.lower().startswith("on") or "http://" in val.lower() or "https://" in val.lower() or "javascript:" in val.lower():
                del tag.attrs[attr]
    return str(svg).encode("utf-8")


def _write_image_derivatives(
    version_dir: Path,
    directory: Path,
    image_bytes: bytes,
    ext: str,
    mime: str,
) -> tuple[AssetDerivative, list[AssetDerivative]]:
    with Image.open(io.BytesIO(image_bytes)) as opened:
        opened.verify()
    with Image.open(io.BytesIO(image_bytes)) as raw_image:
        image = ImageOps.exif_transpose(raw_image)
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise ValueError("Image exceeds the 40M pixel limit.")
        width, height = image.size
        if image.mode not in {"RGB", "RGBA"}:
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")

        orig_path = version_dir / f"original{ext}"
        _atomic_file(orig_path, lambda p: p.write_bytes(image_bytes))

        preview = image.copy()
        preview.thumbnail((960, 1440), Image.Resampling.LANCZOS)
        preview_path = version_dir / "preview.webp"
        _atomic_file(preview_path, lambda p: preview.save(p, format="WEBP", quality=86))

        thumb = image.copy()
        thumb.thumbnail((360, 540), Image.Resampling.LANCZOS)
        thumb_path = version_dir / "thumb.webp"
        _atomic_file(thumb_path, lambda p: thumb.save(p, format="WEBP", quality=80))

        original = AssetDerivative(
            kind="original",
            relative_path=orig_path.relative_to(directory).as_posix(),
            media_type=mime,
            width=width,
            height=height,
            byte_size=len(image_bytes),
        )
        derivatives = [
            AssetDerivative(
                kind="preview",
                relative_path=preview_path.relative_to(directory).as_posix(),
                media_type="image/webp",
                width=preview.width,
                height=preview.height,
                byte_size=preview_path.stat().st_size,
            ),
            AssetDerivative(
                kind="thumb",
                relative_path=thumb_path.relative_to(directory).as_posix(),
                media_type="image/webp",
                width=thumb.width,
                height=thumb.height,
                byte_size=thumb_path.stat().st_size,
            ),
        ]
        return original, derivatives


def _write_video_derivatives(
    version_dir: Path,
    directory: Path,
    video_bytes: bytes,
    ext: str,
    mime: str,
) -> tuple[AssetDerivative, list[AssetDerivative]]:
    orig_path = version_dir / f"original{ext}"
    _atomic_file(orig_path, lambda p: p.write_bytes(video_bytes))
    try:
        probed = probe_media(orig_path)
    except MediaProbeError as error:
        orig_path.unlink(missing_ok=True)
        raise ValueError(f"Could not inspect uploaded footage: {error}") from error

    video_stream = next((s for s in probed.get("streams", []) if s.get("codec_type") == "video"), None)
    if video_stream is None:
        orig_path.unlink(missing_ok=True)
        raise ValueError("Uploaded footage must contain a video stream.")
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    duration = float(probed.get("format", {}).get("duration") or video_stream.get("duration") or 0.0)
    if width <= 0 or height <= 0 or width > MAX_FOOTAGE_DIMENSION or height > MAX_FOOTAGE_DIMENSION or width * height > 9_000_000:
        orig_path.unlink(missing_ok=True)
        raise ValueError("Footage resolution exceeds the 4K studio envelope.")
    if duration <= 0.0 or duration > MAX_FOOTAGE_SECONDS:
        orig_path.unlink(missing_ok=True)
        raise ValueError(f"Footage duration must be between 0 and {int(MAX_FOOTAGE_SECONDS)} seconds.")

    derivatives: list[AssetDerivative] = []
    preview_path = version_dir / "preview.webp"
    thumb_path = version_dir / "thumb.webp"
    frame_cmd = [
        "ffmpeg", "-y", "-i", str(orig_path), "-vframes", "1",
        "-vf", "scale='min(960,iw)':-2", "-f", "webp", str(preview_path),
    ]
    proc = subprocess.run(frame_cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode == 0 and preview_path.is_file():
        with Image.open(preview_path) as img:
            thumb = img.copy()
            thumb.thumbnail((360, 540), Image.Resampling.LANCZOS)
            _atomic_file(thumb_path, lambda p: thumb.save(p, format="WEBP", quality=80))
            derivatives.append(AssetDerivative(
                kind="preview",
                relative_path=preview_path.relative_to(directory).as_posix(),
                media_type="image/webp",
                width=img.width,
                height=img.height,
                byte_size=preview_path.stat().st_size,
            ))
            derivatives.append(AssetDerivative(
                kind="thumb",
                relative_path=thumb_path.relative_to(directory).as_posix(),
                media_type="image/webp",
                width=thumb.width,
                height=thumb.height,
                byte_size=thumb_path.stat().st_size,
            ))
    else:
        raise ValueError("The footage could not produce a usable poster frame.")

    codec = str(video_stream.get("codec_name") or "").lower()
    if codec != "h264" or width > 1080 or ext != ".mp4":
        proxy_path = version_dir / "proxy.mp4"
        proxy_cmd = [
            "ffmpeg", "-y", "-i", str(orig_path), "-vf", "scale='min(1080,iw)':-2",
            "-c:v", "libx264", "-threads", "2", "-maxrate", "2M", "-bufsize", "4M", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", str(proxy_path),
        ]
        proxy_res = subprocess.run(proxy_cmd, capture_output=True, text=True, timeout=120)
        if proxy_res.returncode == 0 and proxy_path.is_file():
            derivatives.append(AssetDerivative(
                kind="proxy",
                relative_path=proxy_path.relative_to(directory).as_posix(),
                media_type="video/mp4",
                width=min(1080, width),
                duration_seconds=round(duration, 3),
                byte_size=proxy_path.stat().st_size,
            ))

    original = AssetDerivative(
        kind="original",
        relative_path=orig_path.relative_to(directory).as_posix(),
        media_type=mime,
        width=width,
        height=height,
        duration_seconds=round(duration, 3),
        byte_size=len(video_bytes),
    )
    return original, derivatives


def _prepare_visual_asset(staging: Path, directory: Path, content: bytes, ext: str):
    if ext == ".svg":
        content = _sanitize_svg(content)
        path = staging / "original.svg"
        path.write_bytes(content)
        original = AssetDerivative(kind="original", relative_path=path.relative_to(directory).as_posix(),
                                   media_type="image/svg+xml", byte_size=len(content))
        return original, [], hashlib.sha256(content).hexdigest()
    if ext in IMAGE_EXTENSIONS:
        try:
            original, derivatives = _write_image_derivatives(staging, directory, content, ext, IMAGE_EXTENSIONS[ext][1])
        except (Image.DecompressionBombError, OSError) as error:
            raise ValueError("Uploaded file is not a valid supported image.") from error
    elif ext in VIDEO_EXTENSIONS:
        original, derivatives = _write_video_derivatives(staging, directory, content, ext, VIDEO_EXTENSIONS[ext])
    else:
        raise ValueError("Unsupported asset file format. Upload PNG, JPEG, WebP, SVG, MP4, MOV, or WebM.")
    return original, derivatives, hashlib.sha256(content).hexdigest()


def add_visual_asset(
    directory: Path,
    *,
    name: str,
    category: AssetCategory,
    content: bytes,
    filename: str,
    asset_id: str | None = None,
    note: str = "",
    tags: list[str] | None = None,
    max_bytes: int = DEFAULT_MAX_ASSET_BYTES,
) -> tuple[AssetLibrary, ProjectAsset, AssetVersion]:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise ValueError("Asset name cannot be empty.")
    if category == "look":
        raise ValueError("Use create_look_asset to store saved looks.")
    if not content:
        raise ValueError("Uploaded asset file is empty.")
    if len(content) > max_bytes:
        raise ValueError(f"Uploaded asset exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")

    ext = Path(filename or "").suffix.lower()
    library = load_asset_library(directory)
    library.check_capacity(len(content))
    target_id = _slug_asset_id(cleaned_name, asset_id)
    existing = library.get(target_id)
    version = _next_version_name(existing)
    version_dir = directory / "assets" / target_id / version
    version_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".asset-upload-", dir=version_dir.parent) as pending:
        staging = Path(pending)
        original, derivatives, digest = _prepare_visual_asset(staging, directory, content, ext)
        library.check_capacity(original.byte_size + sum(item.byte_size for item in derivatives))
        for item in [original, *derivatives]:
            item.relative_path = (version_dir / Path(item.relative_path).name).relative_to(directory).as_posix()
        if version_dir.exists():
            raise ValueError("This asset already has a newer version. Retry the upload.")
        staging.rename(version_dir)

    record = AssetVersion(
        version=version,
        note=note.strip()[:300],
        original=original,
        derivatives=derivatives,
        sha256=digest,
    )
    if existing is None:
        existing = ProjectAsset(
            asset_id=target_id,
            name=cleaned_name[:120],
            category=category,
            tags=_clean_tags(tags),
            latest_version=version,
            versions=[record],
        )
        library.assets.append(existing)
    else:
        existing.name = cleaned_name[:120]
        if tags is not None:
            existing.tags = _clean_tags(tags)
        existing.latest_version = version
        existing.versions.append(record)
    save_asset_library(directory, library)
    return library, existing, record


def create_look_asset(
    directory: Path,
    *,
    name: str,
    look: LookSettings,
    asset_id: str | None = None,
    note: str = "",
) -> tuple[AssetLibrary, ProjectAsset, AssetVersion]:
    cleaned_name = name.strip() or look.name.strip()
    if not cleaned_name:
        raise ValueError("Look name cannot be empty.")
    library = load_asset_library(directory)
    target_id = _slug_asset_id(cleaned_name, asset_id)
    existing = library.get(target_id)
    version = _next_version_name(existing)
    version_dir = directory / "assets" / target_id / version
    saved_look = look.model_copy(update={"look_id": target_id, "name": cleaned_name[:120]})
    payload = saved_look.model_dump_json(indent=2).encode("utf-8")
    library.check_capacity(len(payload))
    version_dir.mkdir(parents=True, exist_ok=True)
    orig_path = version_dir / "look.json"
    _atomic_file(orig_path, lambda p: p.write_bytes(payload))
    record = AssetVersion(
        version=version,
        note=note.strip()[:300],
        original=AssetDerivative(
            kind="original",
            relative_path=orig_path.relative_to(directory).as_posix(),
            media_type="application/json",
            byte_size=len(payload),
        ),
        look=saved_look,
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    if existing is None:
        existing = ProjectAsset(
            asset_id=target_id,
            name=cleaned_name[:120],
            category="look",
            latest_version=version,
            versions=[record],
        )
        library.assets.append(existing)
    else:
        existing.name = cleaned_name[:120]
        existing.latest_version = version
        existing.versions.append(record)
    save_asset_library(directory, library)
    return library, existing, record


def resolve_asset_file(
    directory: Path,
    asset_id: str,
    version: str | None = None,
    *,
    derivative: DerivativeKind = "original",
) -> tuple[Path, str]:
    if not ASSET_ID_PATTERN.fullmatch(asset_id):
        raise LookupError(f"Asset {asset_id} not found.")
    if version is not None and not SAFE_VERSION_PATTERN.fullmatch(version):
        raise LookupError(f"Invalid version {version}.")
    library = load_asset_library(directory)
    asset = library.get(asset_id)
    if asset is None:
        raise LookupError(f"Asset {asset_id} not found.")
    ver = asset.version_record(version)
    chosen: AssetDerivative | None = None
    if derivative != "original":
        chosen = next((d for d in ver.derivatives if d.kind == derivative), None)
        if chosen is None and derivative == "thumb":
            chosen = next((d for d in ver.derivatives if d.kind == "preview"), None)
    if chosen is None:
        chosen = ver.original
    assets_root = (directory / "assets").resolve()
    resolved = (directory / chosen.relative_path).resolve()
    if not resolved.is_relative_to(assets_root) or not resolved.is_file():
        raise LookupError(f"Asset file for {asset_id}@{ver.version} is missing.")
    return resolved, chosen.media_type


def inline_local_assets(html: str, directory: Path) -> str:
    """Convert local assets/... file:// image references to data: URIs for sandboxed browser iframes and standalone HTML."""
    assets_root = (directory / "assets").resolve()
    cache: dict[Path, str] = {}

    def replace(match: re.Match) -> str:
        url = match.group(0)
        raw_path = url[7:] if url.startswith("file://") else ""
        if not raw_path:
            return url
        candidate = Path(raw_path).resolve()
        if not candidate.is_relative_to(assets_root) or not candidate.is_file():
            return url
        if candidate in cache:
            return cache[candidate]
        if candidate.stat().st_size > MAX_INLINE_BYTES:
            return url
        mime, _ = mimetypes.guess_type(candidate.name)
        if mime not in {"image/png", "image/jpeg", "image/webp", "image/svg+xml"}:
            return url
        encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
        data_uri = f"data:{mime};base64,{encoded}"
        cache[candidate] = data_uri
        return data_uri

    return re.sub(r"file://[^\"'\s<>]+", replace, html)
