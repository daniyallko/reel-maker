import asyncio
import base64

from PIL import Image

from app.original_games.qa_runner import verify_game_html
from app.original_games.spec import QAControlAction


RESPONSIVE_GAME = """<!doctype html>
<html><head><style>html,body,canvas{margin:0;width:100%;height:100%;display:block;background:#0d1321;}</style></head>
<body><canvas id="game" width="1280" height="720"></canvas>
<script>
const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");
let phase = "title", x = 200, score = 0;
function draw() {
  ctx.fillStyle = phase === "title" ? "#162038" : "#0b2545";
  ctx.fillRect(0, 0, 1280, 720);
  ctx.fillStyle = "#48cae4";
  ctx.fillRect(x, 320, 64, 64);
  ctx.fillStyle = "#fff";
  ctx.font = "bold 28px sans-serif";
  ctx.fillText(phase === "title" ? "PRESS START" : "SCORE " + score, 60, 70);
}
window.addEventListener("keydown", (e) => {
  if (e.code === "Enter" || e.code === "Space") phase = "playing";
  if (e.code === "ArrowRight") { x += 40; score += 10; }
  if (e.code === "KeyR") { x = 200; score = 0; }
  draw();
});
canvas.addEventListener("click", () => { phase = "playing"; score += 5; draw(); });
window.__GAME_QA__ = { snapshot: () => ({ phase, score, player: { x } }) };
draw();
</script></body></html>"""


FROZEN_GAME = """<!doctype html><html><body><canvas id="game" width="1280" height="720"></canvas>
<script>const ctx = document.getElementById("game").getContext("2d"); ctx.fillStyle="#223"; ctx.fillRect(0,0,1280,720);</script>
</body></html>"""


SANDBOX_STORAGE_BUG_GAME = """<!doctype html><html><body><canvas id="game" width="1280" height="720"></canvas>
<script>localStorage.getItem("broken");</script></body></html>"""


def test_qa_runner_passes_responsive_game_and_generates_sheet_and_thumbnail(tmp_path):
    report = asyncio.run(verify_game_html(
        RESPONSIVE_GAME,
        tmp_path,
        scenarios=[QAControlAction(action="click_center"), QAControlAction(action="key", key="ArrowRight", hold_ms=150)],
    ))
    assert report.passed, report.issues
    assert report.console_errors == 0
    assert report.canvas_changed is True
    assert report.verified_frames >= 4
    assert report.contact_sheet_path.is_file()
    with Image.open(report.contact_sheet_path) as sheet:
        assert sheet.size == (1280, 768)
    assert report.thumbnail_data_url.startswith("data:image/jpeg;base64,")
    assert len(base64.b64decode(report.thumbnail_data_url.split(",", 1)[1])) > 1000
    stages = {snap.get("stage"): snap for snap in report.qa_snapshots}
    assert stages.get("01 Title", {}).get("phase") == "title"
    assert stages.get("03 Active", {}).get("phase") == "playing"
    assert (stages.get("03 Active", {}).get("score") or 0) > 0


def test_qa_runner_rejects_frozen_game_and_sandbox_localstorage_crash(tmp_path):
    frozen = asyncio.run(verify_game_html(FROZEN_GAME, tmp_path / "frozen"))
    assert not frozen.passed
    assert any("respond" in issue.lower() or "frozen" in issue.lower() for issue in frozen.issues)

    broken = asyncio.run(verify_game_html(SANDBOX_STORAGE_BUG_GAME, tmp_path / "broken"))
    assert not broken.passed
    assert broken.console_errors > 0 or any("SecurityError" in issue or "console" in issue.lower() for issue in broken.issues)


def test_qa_runner_does_not_stall_on_hidden_play_button(tmp_path):
    hidden_play_game = RESPONSIVE_GAME.replace(
        "<body>",
        "<body><button style='display:none' type='button'>Play Again</button>",
    )
    report = asyncio.run(verify_game_html(
        hidden_play_game,
        tmp_path / "hidden_play",
        scenarios=[QAControlAction(action="click_start", hold_ms=150), QAControlAction(action="key", key="ArrowRight", hold_ms=150)],
        deadline_seconds=8.0,
    ))
    assert report.passed, report.issues
    assert report.verified_frames >= 4


def test_qa_runner_returns_failed_report_instead_of_raising_on_timeout(tmp_path):
    report = asyncio.run(verify_game_html(RESPONSIVE_GAME, tmp_path / "timeout", deadline_seconds=0.01))
    assert not report.passed
    assert any("aborted cleanly" in issue.lower() for issue in report.issues)


def test_qa_runner_blocks_outbound_fetch_and_normalizes_key_first_scenarios(tmp_path):
    fetch_bug = RESPONSIVE_GAME.replace(
        "draw();",
        "draw(); fetch('https://example.com/telemetry').catch(() => {});",
    )
    blocked = asyncio.run(verify_game_html(fetch_bug, tmp_path / "fetch_bug"))
    assert not blocked.passed
    assert any("fetch" in issue.lower() or "request" in issue.lower() or "console" in issue.lower() for issue in blocked.issues)

    # Pure key-first scenario (without click_start or pointer focus) using non-canonical planner key strings
    key_first = asyncio.run(verify_game_html(
        RESPONSIVE_GAME,
        tmp_path / "key_first",
        scenarios=[
            QAControlAction(action="key", key="Space / Enter", hold_ms=120),
            QAControlAction(action="key", key="Right", hold_ms=150),
        ],
    ))
    assert key_first.passed, key_first.issues
