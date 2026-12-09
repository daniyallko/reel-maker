"""Deterministic self-contained HTML5 game bundler and offline CSP enforcer."""
import re
from pathlib import Path

from bs4 import BeautifulSoup

MAX_HTML_BYTES = 4_500_000
CSP_POLICY = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:; "
    "media-src data: blob:; "
    "worker-src blob:; "
    "connect-src 'none'"
)
EXTERNAL_URL_RE = re.compile(r"^\s*(?:https?:|//|ws:|wss:)", re.IGNORECASE)
CSS_EXTERNAL_URL_RE = re.compile(r"url\(\s*['\"]?\s*(?:https?:|//)", re.IGNORECASE)
CSS_IMPORT_EXTERNAL_RE = re.compile(r"@import\s+(?:url\()?\s*['\"]?\s*(?:https?:|//)", re.IGNORECASE)
RELATIVE_ES_IMPORT_RE = re.compile(r"^\s*import\s+(?:[^;\n]*\bfrom\s+)?['\"]\.\.?/", re.MULTILINE)
CLOSING_SCRIPT_RE = re.compile(r"</script", re.IGNORECASE)
CLOSING_STYLE_RE = re.compile(r"</style", re.IGNORECASE)


def _resolve_workspace_file(workspace: Path, base_dir: Path, raw_ref: str) -> Path:
    ref = raw_ref.strip()
    if not ref or EXTERNAL_URL_RE.match(ref):
        raise ValueError(f"External URL references are not allowed in standalone games: {ref}")
    clean_ref = ref.split("#", 1)[0].split("?", 1)[0]
    root = workspace.resolve()
    target = (root / clean_ref.lstrip("/")).resolve() if clean_ref.startswith("/") else (base_dir / clean_ref).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Asset reference points outside the build workspace: {raw_ref}")
    if not target.is_file():
        raise ValueError(f"Referenced workspace asset was not found: {raw_ref}")
    return target


def _pick_entry_file(workspace: Path, preferred: str) -> Path:
    root = workspace.resolve()
    for candidate_rel in (preferred, "dist/index.html", "src/index.html", "index.html"):
        clean = candidate_rel.strip().lstrip("/")
        if not clean:
            continue
        candidate = (root / clean).resolve()
        if (candidate == root or root in candidate.parents) and candidate.is_file():
            return candidate
    raise ValueError("No index.html entry file was produced in the build workspace.")


def _validate_css(css_text: str) -> str:
    if CSS_EXTERNAL_URL_RE.search(css_text) or CSS_IMPORT_EXTERNAL_RE.search(css_text):
        raise ValueError("External CSS URL references are not allowed in standalone games.")
    return CLOSING_STYLE_RE.sub(r"<\\/style", css_text)


def _escape_inline_script(source: str) -> str:
    return CLOSING_SCRIPT_RE.sub(r"<\\/script", source)


def bundle_game_html(workspace: Path, entry_file: str = "dist/index.html") -> str:
    entry = _pick_entry_file(workspace, entry_file)
    raw_html = entry.read_text(encoding="utf-8")
    soup = BeautifulSoup(raw_html, "html.parser")

    for forbidden_tag in soup.find_all(["iframe", "object", "embed", "base"]):
        forbidden_tag.decompose()
    for csp_meta in soup.find_all("meta", attrs={"http-equiv": re.compile("^content-security-policy$", re.IGNORECASE)}):
        csp_meta.decompose()

    for link in list(soup.find_all("link")):
        href = link.get("href")
        rel = [item.lower() for item in (link.get("rel") or [])]
        if href and ("stylesheet" in rel or str(href).split("?", 1)[0].endswith(".css")):
            css_path = _resolve_workspace_file(workspace, entry.parent, str(href))
            style_tag = soup.new_tag("style")
            style_tag.string = _validate_css(css_path.read_text(encoding="utf-8"))
            link.replace_with(style_tag)
        elif href and EXTERNAL_URL_RE.match(str(href)):
            raise ValueError(f"External URL references are not allowed in standalone games: {href}")
        else:
            link.decompose()

    for style in soup.find_all("style"):
        if style.string:
            style.string.replace_with(_validate_css(style.string))

    for tag in soup.find_all(True):
        inline_style = tag.get("style")
        if isinstance(inline_style, str):
            _validate_css(inline_style)
        for attr in ("src", "href", "poster", "action"):
            val = tag.get(attr)
            if isinstance(val, str) and EXTERNAL_URL_RE.match(val):
                raise ValueError(f"External URL references are not allowed in standalone games: {val}")

    for script in list(soup.find_all("script")):
        src = script.get("src")
        if src:
            js_path = _resolve_workspace_file(workspace, entry.parent, str(src))
            content = js_path.read_text(encoding="utf-8")
            if RELATIVE_ES_IMPORT_RE.search(content):
                raise ValueError(f"Unresolved ES module import in {src}; use classic <script src> tags or bundle scripts first.")
            inline_script = soup.new_tag("script")
            if script.get("type"):
                inline_script["type"] = script["type"]
            inline_script.string = _escape_inline_script(content)
            script.replace_with(inline_script)
        elif script.string:
            if RELATIVE_ES_IMPORT_RE.search(script.string):
                raise ValueError("Unresolved ES module import in inline <script>; use classic <script src> tags or inline code.")
            script.string.replace_with(_escape_inline_script(script.string))

    policy = soup.new_tag("meta", attrs={"http-equiv": "Content-Security-Policy", "content": CSP_POLICY})
    if soup.head:
        soup.head.insert(0, policy)
    elif soup.html:
        head = soup.new_tag("head")
        head.append(policy)
        soup.html.insert(0, head)
    else:
        soup.insert(0, policy)

    bundled = str(soup)
    if len(bundled.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("Bundled standalone game exceeded the 4.5 MB HTML budget.")
    return bundled
