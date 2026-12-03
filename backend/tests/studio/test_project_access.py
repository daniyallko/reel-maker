from types import SimpleNamespace
import base64
import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.main import app, dashboard, project_access, settings
from app.project_access import DashboardIdentity, actor_id
from app.studio.schemas import StudioProjectSnapshot


@pytest.fixture
async def private_studio(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "deploy_origin_secret", "origin-test-secret")
    monkeypatch.setattr(settings, "access_team_domain", "https://test.cloudflareaccess.com")
    monkeypatch.setattr(settings, "access_audience", "test-dashboard")

    async def verify(assertion, issuer, audience):
        assert issuer == settings.access_team_domain and audience == settings.access_audience
        return actor_id(issuer, assertion) if assertion in {"owner", "viewer", "other"} else None

    monkeypatch.setattr(dashboard, "verify", verify)
    store = project_access(tmp_path / ".studio-state" / "projects.sqlite3")
    store.register("access-check", "studio", actor_id(settings.access_team_domain, "owner"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, store


def headers(subject):
    return {"X-Reel-Origin-Secret": "origin-test-secret", "X-Reel-Dashboard-Assertion": subject}


@pytest.mark.asyncio
async def test_dashboard_assertion_requires_valid_signature_and_audience(monkeypatch):
    def encoded(value):
        return base64.urlsafe_b64encode(value).decode().rstrip("=")

    def key_value(value):
        return encoded(value.to_bytes((value.bit_length() + 7) // 8, "big"))

    identity = DashboardIdentity()
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private_key.public_key().public_numbers()

    async def jwks(*_):
        return {"test": {"n": key_value(numbers.n), "e": key_value(numbers.e)}}

    monkeypatch.setattr(identity, "_keys", jwks)
    issuer = "https://test.cloudflareaccess.com"
    head = encoded(json.dumps({"alg": "RS256", "kid": "test"}).encode())
    body = encoded(json.dumps({"sub": "owner", "aud": ["dashboard"], "iss": issuer,
                               "exp": time.time() + 60}).encode())
    payload = f"{head}.{body}"
    signature = private_key.sign(payload.encode(), padding.PKCS1v15(), hashes.SHA256())
    assertion = f"{payload}.{encoded(signature)}"
    assert await identity.verify(assertion, issuer, "dashboard") == actor_id(issuer, "owner")
    assert await identity.verify(assertion, issuer, "different-audience") is None
    assert await identity.verify(f"{payload}.{encoded(b'ignored signature')}", issuer, "dashboard") is None


@pytest.mark.asyncio
async def test_project_owner_can_share_and_revoke_but_viewer_cannot_edit(private_studio, monkeypatch):
    from app.studio.api import manager

    client, _ = private_studio
    snapshot = StudioProjectSnapshot(id="access-check", status="queued", source_url="inline://text",
                                     style="launch", voice="Fenrir", created_at=0)
    monkeypatch.setattr(manager, "get", lambda _: SimpleNamespace(snapshot=lambda: snapshot))
    url = "/api/studio/projects/access-check"
    assert (await client.get(url)).status_code == 403
    assert (await client.get(url, headers=headers("other"))).status_code == 404
    assert (await client.get(url, headers=headers("owner"))).status_code == 200
    assert (await client.get("/api/projects/access-check", headers=headers("owner"))).status_code == 404
    response = await client.put(f"{url}/grants", headers=headers("owner"),
                                json={"subject": "viewer", "role": "viewer"})
    assert response.status_code == 200
    assert (await client.get(url, headers=headers("viewer"))).status_code == 200
    assert (await client.put(f"{url}/edit", headers=headers("viewer"), json={})).status_code == 404
    assert (await client.delete(f"{url}/grants/viewer", headers=headers("viewer"))).status_code == 404
    assert (await client.delete(f"{url}/grants/viewer", headers=headers("owner"))).status_code == 200
    assert (await client.get(url, headers=headers("viewer"))).status_code == 404


@pytest.mark.asyncio
async def test_viewer_gets_the_approved_timeline_without_private_editor_notes(private_studio, monkeypatch):
    from app.schemas import ProjectStatus
    from app.studio.api import manager
    from app.studio.html_reel import ReelNoteInput, add_note, write_json
    from app.studio.providers import mock_storyboard

    client, _ = private_studio
    project = settings.data_dir / "access-check"
    (project / "audio").mkdir(parents=True)
    (project / "audio/narration.wav").touch()
    (project / "motion.txt").touch()
    board = mock_storyboard("launch", "Fenrir")
    write_json(project / "storyboard.json", board)
    add_note(project, board.duration, ReelNoteInput(frame=5, text="Private editorial feedback"))
    monkeypatch.setattr(manager, "get", lambda _: SimpleNamespace(
        status=ProjectStatus.COMPLETE, directory=project, output=SimpleNamespace(duration=board.duration)))
    url = "/api/studio/projects/access-check"
    grant = await client.put(f"{url}/grants", headers=headers("owner"), json={"subject": "viewer", "role": "viewer"})
    assert grant.status_code == 200
    owner = await client.get(f"{url}/edit", headers=headers("owner"))
    assert owner.json()["notes"][0]["text"] == "Private editorial feedback"
    viewer = await client.get(f"{url}/edit", headers=headers("viewer"))
    assert viewer.json()["can_edit"] is False and viewer.json()["notes"] == []
    assert viewer.json()["clips"] == owner.json()["clips"]
    assert (await client.get(f"{url}/scene-draft", headers=headers("viewer"))).status_code == 404


@pytest.mark.asyncio
async def test_upload_limit_counts_body_bytes_when_length_is_unknown(monkeypatch):
    monkeypatch.setattr(settings, "studio_upload_mib", 2)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        boundary = "audit-fixture"

        async def oversized():
            yield f'--{boundary}\r\nContent-Disposition: form-data; name="source"\r\n\r\n'.encode()
            yield b"x" * (2 * 1024 * 1024)
            yield f"\r\n--{boundary}--\r\n".encode()

        response = await client.post("/api/studio/projects/inputs", content=oversized(), headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        })
    assert response.status_code == 413
