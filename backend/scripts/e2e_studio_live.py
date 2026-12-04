import os
from pathlib import Path
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import ANTIGRAVITY_MODEL
from app.studio.timebase import DIRECTED_TARGET_FRAMES, FPS

BASE = os.environ.get("STUDIO_TEST_BASE", "http://127.0.0.1:8000").rstrip("/")


def main():
    if os.environ.get("STUDIO_LIVE") != "1":
        raise SystemExit("Set STUDIO_LIVE=1 to opt into a model-backed smoke test.")
    topic = os.environ.get("STUDIO_TEST_TOPIC", "").strip()
    search_public = os.environ.get("STUDIO_TEST_SEARCH_PUBLIC", "1") == "1"
    style = os.environ.get("STUDIO_STYLE", "tech_launch")
    quality_mode = os.environ.get("STUDIO_QUALITY_MODE", "strict")
    with httpx.Client(timeout=120) as client:
        if topic:
            response = client.post(
                f"{BASE}/api/studio/projects/inputs",
                files={
                    "source": (None, topic),
                    "style": (None, style),
                    "voice": (None, "Fenrir"),
                    "quality_mode": (None, quality_mode),
                    "search_public": (None, str(search_public).lower()),
                },
            )
            expected_url = "inline://text"
        else:
            expected_url = os.environ.get("STUDIO_TEST_URL", "https://example.com")
            response = client.post(
                f"{BASE}/api/studio/projects",
                json={"url": expected_url, "style": style, "voice": "Fenrir", "quality_mode": quality_mode},
            )
        response.raise_for_status()
        project_id = response.json()["id"]
        print(f"LINK2REEL live project: {project_id}", flush=True)
        deadline = time.time() + 900
        while time.time() < deadline:
            snapshot = client.get(f"{BASE}/api/studio/projects/{project_id}").json()
            if snapshot["status"] == "complete":
                assert snapshot["source_url"] == expected_url, (snapshot["source_url"], expected_url)
                output = snapshot["output"]
                assert output["production_provider"] == "Antigravity CLI"
                assert output["production_models"] == [ANTIGRAVITY_MODEL]
                assert output["duration"] == DIRECTED_TARGET_FRAMES / FPS
                assert 4 <= len(output["scenes"]) <= 16
                assert output["html_url"] and output["review_label"]
                if snapshot["quality_mode"] == "strict":
                    assert output["claim_verification"] == "verified"
                    assert output["review_label"] == "Antigravity CLI-reviewed animation"
                if topic and search_public:
                    external_sources = [source for source in output["sources"] if source["url"].startswith(("http://", "https://"))]
                    assert external_sources, "Live topic smoke did not use external research"
                    script = output["script"].casefold()
                    for template_copy in ("behind the landing page", "the story behind the page", "the takeaway is simple"):
                        assert template_copy not in script, template_copy
                frame = client.get(f"{BASE}/api/studio/projects/{project_id}/frame")
                assert frame.status_code == 200 and "seekTo" in frame.text
                editor = client.get(f"{BASE}/api/studio/projects/{project_id}/edit")
                editor.raise_for_status()
                assert editor.json()["total_frames"] == DIRECTED_TARGET_FRAMES
                print({
                    "status": "passed",
                    "project_id": project_id,
                    "source_url": snapshot["source_url"],
                    "title": output["title"],
                    "duration": output["duration"],
                    "scenes": len(output["scenes"]),
                    "sources": len(output["sources"]),
                    "public_research_requested": bool(topic and search_public),
                    "review_label": output.get("review_label"),
                }, flush=True)
                return
            if snapshot["status"] == "failed":
                raise RuntimeError(snapshot.get("error") or "Studio production failed")
            time.sleep(5)
        raise TimeoutError("Studio production exceeded 15 minutes")


if __name__ == "__main__":
    main()
