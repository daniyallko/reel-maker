import subprocess
from pathlib import Path

import asyncio
import hashlib
import math
import re
import shlex
import tempfile

from playwright.async_api import async_playwright

from app.media.probe import probe_media
from app.schemas import QAResult
from app.studio.schemas import Storyboard, StudioAsset, StudioAudio, StudioOutput
from app.studio.terminal import terminal_event
from app.studio.urls import configure_offline_page, localize_motion_html

SAMPLE_OUTPUT = Path(__file__).resolve().parents[2] / "assets" / "link2reel" / "sample-output"
SFX_FILES = {"whoosh": ("whoosh.wav", 0.35), "pop": ("pop.wav", 0.35), "bass_drop": ("drop.wav", 0.45)}


def frame_count(storyboard: Storyboard, fps: int = 30) -> int:
    return round(storyboard.duration * fps)


def ass_time(seconds: float) -> str:
    return _ass_time_from_centiseconds(max(0, round(seconds * 100)))


def _ass_time_from_centiseconds(centiseconds: int) -> str:
    hours, remainder = divmod(centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centiseconds:02d}"


def is_light_color(hex_color: str) -> bool:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return False
    try:
        r, g, b = (int(cleaned[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return False
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) > 0.58


def write_ass_captions(storyboard: Storyboard, durations: list[float], output: Path, light_bg: bool = False, font: str = "", cues=None) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    style_line = (
        "Style: Default,Liberation Sans Narrow,64,&H001C1B18,&H000000FF,&H00F4F1EA,&H80F4F1EA,-1,0,0,0,100,100,0,0,1,4,0,2,50,50,240,0"
        if light_bg else
        "Style: Default,Liberation Sans Narrow,64,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,0,2,50,50,240,0"
    )
    if storyboard.directed_motion:
        style_line = (
            "Style: Default,Liberation Sans,78,&H00FFFFFF,&H000000FF,&H0015100D,&H0015100D,"
            "-1,0,0,0,100,100,0,0,3,9,0,2,75,75,245,0"
        )
    if font:
        style_line = re.sub(r"^Style: Default,[^,]+", f"Style: Default,{font}", style_line)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style_line,
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for cue in caption_cues(storyboard, durations) if cues is None else cues:
        text = cue["text"].replace("\\", "＼").replace("{", "｛").replace("}", "｝")
        lines.append(f"Dialogue: 0,{ass_time(cue['start'])},{ass_time(cue['end'])},Default,,0,0,0,,{text}")
    output.write_text("\n".join(lines), encoding="utf-8")
    return output


def caption_cues(storyboard: Storyboard, durations: list[float]):
    for index, scene in enumerate(storyboard.scenes):
        words = scene.narration.split()
        if storyboard.directed_motion:
            groups = []
            phrase = []
            modern = getattr(storyboard, "timing_version", 1) == 2
            limit = (5, 32) if modern else (4, 25)
            punctuation = (".", ",", "!", "?", ";", ":")
            for position, word in enumerate(words):
                if phrase and (len(phrase) >= limit[0] or len(" ".join([*phrase, word])) > limit[1]):
                    lone_word = position == len(words) - 1 or word.endswith(punctuation)
                    if modern and len(phrase) > 1 and (lone_word or word.lower().strip(".,!?") in {"up", "off", "out", "back", "down"}
                                                       or phrase[-1].lower() in {"a", "an", "the", "and", "to", "with"}):
                        tail = phrase.pop()
                        groups.append(" ".join(phrase))
                        phrase[:] = [tail]
                    else:
                        groups.append(" ".join(phrase))
                        phrase.clear()
                phrase.append(word)
                if modern and len(phrase) > 1 and word.endswith(punctuation):
                    groups.append(" ".join(phrase))
                    phrase.clear()
            if phrase:
                groups.append(" ".join(phrase))
            words = groups
        total_characters = max(1, sum(max(1, len(word)) for word in words))
        cursor = scene.start
        scene_duration = max(0.0, durations[index]) if index < len(durations) else scene.end - scene.start
        narration_end = min(scene.end, scene.start + scene_duration)
        scene_start_cs = max(0, math.ceil(scene.start * 100 - 1e-9))
        narration_end_cs = max(scene_start_cs, math.floor(narration_end * 100 + 1e-9))
        for word in words:
            duration = scene_duration * max(1, len(word)) / total_characters
            end = min(narration_end, cursor + duration)
            if narration_end_cs > scene_start_cs:
                start_cs = min(
                    narration_end_cs - 1,
                    max(scene_start_cs, round(cursor * 100)),
                )
                end_cs = max(
                    start_cs + 1,
                    min(narration_end_cs, math.floor(end * 100 + 1e-9)),
                )
                yield {"start": start_cs / 100, "end": end_cs / 100, "text": word}
            cursor = end


def build_mix_command(project_dir: Path, storyboard: Storyboard, voice: Path, music: Path | None, captions: Path,
                      output: Path, piped: bool = False, mixed: bool = False, embedded_captions: bool = False) -> list[str]:
    frames = project_dir / "frames" / "frame-%06d.png"
    subtitle_path = str(captions).replace(":", "\\:").replace("'", "\\'")
    sfx_dir = Path(__file__).resolve().parents[2] / "assets" / "music" / "sfx"
    sfx_inputs = []
    sfx_input_indexes = {}
    sfx_filters = []
    mix_inputs = ["[ducked]", "[vo]"]
    for scene in storyboard.scenes:
        if scene.sfx == "none":
            continue
        if scene.sfx not in sfx_input_indexes:
            sfx_input_indexes[scene.sfx] = len(sfx_inputs) + 3
            sfx_inputs.append(sfx_dir / SFX_FILES[scene.sfx][0])
        input_index = sfx_input_indexes[scene.sfx]
        delay = round(scene.start * 1000)
        label = f"sfx{len(sfx_filters)}"
        volume = SFX_FILES[scene.sfx][1]
        sfx_filters.append(f"[{input_index}:a]adelay={delay}|{delay},volume={volume}[{label}]")
        mix_inputs.append(f"[{label}]")
    filter_graph = ";".join([
        f"[1:a]aresample=48000,apad,atrim=0:{storyboard.duration},asplit=2[vo][sc]",
        f"[2:a]aloop=loop=-1:size=48000*22,atrim=0:{storyboard.duration},volume=0.42[music]",
        "[music][sc]sidechaincompress=threshold=0.025:ratio=8:attack=20:release=350[ducked]",
        *sfx_filters,
        f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aout]",
        f"[0:v]subtitles='{subtitle_path}'[vout]",
    ])
    sfx_args = [argument for path in sfx_inputs for argument in ("-i", str(path))]
    video_input = (
        ["-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", "30", "-i", "-"]
        if piped else
        ["-framerate", "30", "-i", str(frames)]
    )
    return [
        "ffmpeg", "-y",
        *video_input,
        "-i", str(voice),
        *([] if mixed else (["-i", str(music)] if music else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])),
        *([] if mixed else sfx_args),
        *([] if embedded_captions else ["-filter_complex_threads", "1", "-filter_complex",
            f"[0:v]subtitles='{subtitle_path}'[vout]" if mixed else filter_graph]),
        "-map", "0:v" if embedded_captions else "[vout]", "-map", "1:a" if mixed else "[aout]",
        "-t", str(storyboard.duration), "-r", "30",
        "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", str(output),
    ]


async def capture_motion_frames(html: str, project_dir: Path, storyboard: Storyboard) -> Path:
    frames_dir = project_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    cache_key = hashlib.sha256(html.encode("utf-8")).hexdigest()
    marker = frames_dir / ".cache-key"
    if marker.exists() and marker.read_text() == cache_key and len(list(frames_dir.glob("frame-*.png"))) == frame_count(storyboard):
        return frames_dir
    for path in frames_dir.glob("frame-*.png"):
        path.unlink()
    marker.write_text(cache_key)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920})
        server = await configure_offline_page(page, project_dir)
        await page.set_content(localize_motion_html(html, project_dir, server.base_url), wait_until="load")
        for index in range(frame_count(storyboard)):
            timestamp = index / 30
            await page.evaluate(f"window.seekTo({timestamp})")
            await page.screenshot(path=str(frames_dir / f"frame-{index + 1:06d}.png"))
        await browser.close()
        server.close()
    return frames_dir


async def render_directed_preview(html: str, storyboard: Storyboard, audio: StudioAudio, project_dir: Path) -> Path:
    destination = project_dir / "output" / "motion-preview.mp4"
    destination.parent.mkdir(exist_ok=True)
    write_ass_captions(storyboard, audio.durations, audio.captions_path)
    with tempfile.TemporaryDirectory(dir=project_dir) as temporary:
        frames = Path(temporary)
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1/3)
            server = await configure_offline_page(page, project_dir)
            try:
                await page.set_content(localize_motion_html(html, project_dir, server.base_url), wait_until="load")
                for i in range(math.ceil(storyboard.duration * 6)):
                    await page.evaluate("t => window.seekTo(t)", i / 6)
                    await page.screenshot(path=frames / f"{i:04}.jpg", type="jpeg", quality=70)
            finally:
                await browser.close()
                server.close()
        command = ["ffmpeg", "-y", "-framerate", "6", "-i", str(frames / "%04d.jpg"),
                   "-i", str(audio.voice_path), "-vf", f"subtitles={audio.captions_path.name}",
                   "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac",
                   "-movflags", "+faststart", str(destination)]
        await asyncio.to_thread(subprocess.run, command, cwd=audio.captions_path.parent, check=True,
                                capture_output=True, timeout=120)
    return destination


async def stream_motion_to_ffmpeg(html: str, project_dir: Path, storyboard: Storyboard, command: list[str]) -> None:
    command = [command[0], "-nostats", "-progress", "pipe:1", *command[1:]]
    await terminal_event("export", "command", shlex.join(command))
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdin is not None and process.stderr is not None
    stderr = asyncio.create_task(process.stderr.read())

    async def report_progress():
        frames = 0
        async for line in process.stdout:
            key, _, value = line.decode("ascii", errors="replace").strip().partition("=")
            if key == "frame" and value.isdecimal():
                frames = int(value)
            if key == "progress":
                await terminal_event("export", "output", f"Encoded {frames}/{frame_count(storyboard)} frames.", stream="stdout")

    reporter = asyncio.create_task(report_progress())
    try:
        async with asyncio.timeout(600), async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page(viewport={"width": 1080, "height": 1920}, service_workers="block")
            server = await configure_offline_page(page, project_dir)
            try:
                await page.set_content(localize_motion_html(html, project_dir, server.base_url), wait_until="load")
                for index in range(frame_count(storyboard)):
                    await page.evaluate("t => window.seekTo(t)", index / 30)
                    process.stdin.write(await page.screenshot(type="jpeg", quality=92))
                    await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                process.stdin.close()
                await browser.close()
                server.close()
            await process.wait()
            if process.returncode:
                await terminal_event("export", "error", (await stderr).decode("utf-8", errors="replace")[-2000:], stream="stderr")
                raise RuntimeError((await stderr).decode("utf-8", errors="replace")[-5000:])
            await terminal_event("export", "exit", "FFmpeg exited with status 0.")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        await stderr
        await reporter


class MotionRenderer:
    async def render(self, html: str, storyboard: Storyboard, assets: list[StudioAsset], audio: StudioAudio, project_dir: Path, output_dir: Path | None = None, source_url: str | None = None, critique_scores: dict[str, int] | None = None, quality_mode: str = "strict", review_label: str | None = None, light_bg: bool = False, piped: bool = False) -> StudioOutput:
        write_ass_captions(storyboard, audio.durations, audio.captions_path, light_bg=light_bg)
        output_path = (output_dir or project_dir / "output") / "trailer.mp4"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if piped:
            command = build_mix_command(project_dir, storyboard, audio.voice_path, audio.music_path, audio.captions_path, output_path, piped=True)
            await stream_motion_to_ffmpeg(html, project_dir, storyboard, command)
        else:
            await capture_motion_frames(html, project_dir, storyboard)
            command = build_mix_command(project_dir, storyboard, audio.voice_path, audio.music_path, audio.captions_path, output_path, piped=False)
            result = await asyncio.to_thread(subprocess.run, command, capture_output=True, text=True, timeout=600)
            if result.returncode:
                raise RuntimeError(result.stderr[-5000:])
        thumbnail = next((asset for asset in assets if asset.kind == "thumbnail"), assets[-1])
        script = "\n\n".join(f"{scene.headline}\n{scene.narration}" for scene in storyboard.scenes)
        output = StudioOutput(
            narration_voice=audio.narration_voice,
            title=storyboard.title,
            trailer_url=f"/media/{project_dir.name}/{output_path.relative_to(project_dir)}",
            thumbnail_url=thumbnail.url,
            preview_url=audio.preview_url,
            duration=storyboard.duration,
            bpm=storyboard.bpm,
            scenes=storyboard.scenes,
            sources=storyboard.sources,
            script=script,
            source_url=source_url or (storyboard.sources[0].url if storyboard.sources else None),
            style=storyboard.style,
            voice=storyboard.voice,
            quality_mode=quality_mode,
            review_label=review_label,
            critique_scores=critique_scores or {},
        )
        if storyboard.directed_motion:
            from app.studio.vision import rendered_contact_sheet
            await asyncio.to_thread(rendered_contact_sheet, output_path, storyboard, project_dir)
        if not storyboard.directed_motion or output_dir is not None:
            (output_path.parent / "studio-output.json").write_text(output.model_dump_json(indent=2), encoding="utf-8")
        return output


def verify_studio_video(path: Path, expected_duration: float | None = None, *, allow_silence=False) -> QAResult:
    errors: list[str] = []
    duration = width = height = 0
    has_audio = False
    try:
        data = probe_media(path)
        video = next(stream for stream in data["streams"] if stream["codec_type"] == "video")
        audio = next((stream for stream in data["streams"] if stream["codec_type"] == "audio"), None)
        duration = float(data["format"]["duration"])
        width, height = int(video["width"]), int(video["height"])
        has_audio = audio is not None
        if expected_duration is not None and abs(duration - expected_duration) > 0.05:
            errors.append(f"Expected {expected_duration:.2f}s, received {duration:.2f}s")
        if expected_duration is None and not 30 <= duration <= 40:
            errors.append(f"Duration {duration:.2f}s is outside 30–40 seconds")
        if (width, height) != (1080, 1920):
            errors.append(f"Expected 1080×1920, received {width}×{height}")
        if video.get("codec_name") != "h264":
            errors.append(f"Expected H.264 video, received {video.get('codec_name')}")
        frame_rate = video.get("r_frame_rate", "0/1")
        numerator, denominator = (int(part) for part in frame_rate.split("/", 1))
        if denominator == 0 or numerator / denominator != 30:
            errors.append(f"Expected 30fps video, received {frame_rate}")
        if not has_audio:
            errors.append("Audio stream is missing")
        else:
            if audio.get("codec_name") != "aac":
                errors.append(f"Expected AAC audio, received {audio.get('codec_name')}")
            audio_duration = float(audio.get("duration", duration))
            if abs(audio_duration - duration) > 0.1:
                errors.append(f"Audio/video duration mismatch: {abs(audio_duration - duration):.2f}s")
        decode = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
                                capture_output=True, text=True, timeout=90)
        if decode.returncode or decode.stderr.strip():
            errors.append(decode.stderr.strip() or "Frame decode failed")
        if has_audio and not allow_silence:
            volume = subprocess.run([
                "ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                "-af", "volumedetect", "-f", "null", "-",
            ], capture_output=True, text=True, timeout=60)
            if volume.returncode:
                errors.append(volume.stderr.strip() or "Audio volume inspection failed")
            else:
                match = re.search(r"mean_volume:\s*(-inf|-?\d+(?:\.\d+)?)\s*dB", volume.stderr)
                if not match:
                    errors.append("Audio volume could not be measured")
                elif match.group(1) == "-inf" or float(match.group(1)) < -50:
                    errors.append("Audio is silent or below -50 dB")
    except (KeyError, StopIteration, ValueError, RuntimeError, FileNotFoundError, subprocess.TimeoutExpired) as error:
        errors.append(str(error))
    return QAResult(valid=not errors, duration=duration, width=width, height=height, has_audio=has_audio, errors=errors)
