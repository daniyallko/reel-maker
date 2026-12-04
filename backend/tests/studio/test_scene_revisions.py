from types import SimpleNamespace

import pytest

from app.config import Settings
from app.studio.direction import DirectedReview
from app.studio.html_reel import ReelNoteInput, add_note, load_motion, read_edits, write_json
from app.studio.directed_reel import compose_film_html
from app.studio.motion import sanitize_motion_html
from app.studio.motion_recipes import MotionRecipe, VectorLayer
from app.studio.providers import mock_storyboard
from app.studio.scene_revisions import SceneRevisionPlan, SceneRevisions, SceneTreatment, shot_body


def directed_fixture(tmp_path):
    directory = tmp_path / "project"
    directory.mkdir()
    board = mock_storyboard("launch", "Fenrir").model_copy(update={"directed_motion": True})
    bodies = [f"ctx.fillStyle = P.accent; ctx.fillRect({290 + i * 50} + localT * 5, 780, 140, 100);"
              for i, _ in enumerate(board.scenes)]
    html = sanitize_motion_html(compose_film_html(board, {}, bodies))
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    write_json(directory / "storyboard.json", board)
    note = add_note(directory, board.duration, ReelNoteInput(frame=20, text="Spread the circles in the first scene."))
    job = SimpleNamespace(directory=directory, output=SimpleNamespace(production_provider="Antigravity CLI"), ai_models=())
    return job, board, note, html


def recipe(label=""):
    return MotionRecipe(layers=[
        VectorLayer(shape="circle", x=0.3, y=0.45, motion="move", dx=0.38, label=label),
        VectorLayer(shape="ring", x=0.45, y=0.4), VectorLayer(shape="line", x=0.5, y=0.5),
    ])


@pytest.mark.asyncio
async def test_reviewed_scene_requires_apply_and_can_be_restored(tmp_path, monkeypatch):
    job, board, note, original = directed_fixture(tmp_path)
    calls = []

    async def generate(_provider, prompt, pictures=(), *, stage, schema):
        calls.append(stage)
        assert note.text in prompt
        if schema is SceneRevisionPlan:
            return SceneRevisionPlan(treatment=SceneTreatment(focus_x=0.42, focus_y=0.48, zoom=1.12)).model_dump_json()
        assert schema is DirectedReview
        assert len(pictures) == 2 and pictures[0].read_bytes() != pictures[1].read_bytes()
        return DirectedReview(usable=True, issues="The new motion is clear.").model_dump_json()

    monkeypatch.setattr("app.studio.scene_revisions.AntigravityProvider.generate", generate)
    revisions = SceneRevisions()
    directory = job.directory
    draft = revisions.start(job, Settings(_env_file=None), note.id, 0)
    with pytest.raises(ValueError, match="reviewed"):
        revisions.apply(directory, draft.id, 0)
    await revisions.tasks[directory]
    assert revisions.read(directory).status == "ready"
    assert revisions.preview(directory, draft.id, "before").read_bytes().startswith(b"\x89PNG")
    assert calls == ["motion_revision", "visual_review"]
    assert load_motion(directory) == original
    with pytest.raises(ValueError, match="changed"):
        revisions.apply(directory, draft.id, 2)
    edits = revisions.apply(directory, draft.id, 0)
    assert edits.notes[0].status == "resolved" and edits.revision == 1
    start, end = shot_body(original, 0, len(board.scenes))
    revised = load_motion(directory)
    left, right = shot_body(revised, 0, len(board.scenes))
    assert revised[:left] == original[:start] and revised[right:] == original[end:]
    assert revised[left:right] != original[start:end]
    assert original[start:end] in revised[left:right]
    assert (directory / "motion.txt").read_text(encoding="utf-8") == original
    restored = revisions.restore(directory, 1)
    assert restored.notes[0].status == "open"
    assert revisions.read(directory).status == "restored"
    assert load_motion(directory) == original


@pytest.mark.asyncio
async def test_draft_with_unapproved_label_never_becomes_publishable(tmp_path, monkeypatch):
    job, _board, note, original = directed_fixture(tmp_path)

    async def generate(*_args, **_kwargs):
        return SceneRevisionPlan(recipe=recipe("Unapproved numerical claim")).model_dump_json()

    monkeypatch.setattr("app.studio.scene_revisions.AntigravityProvider.generate", generate)
    revisions = SceneRevisions()
    directory = job.directory
    draft = revisions.start(job, Settings(_env_file=None), note.id, 0)
    await revisions.tasks[directory]
    assert revisions.read(directory).status == "failed"
    assert read_edits(directory).revision == 0
    with pytest.raises(LookupError):
        revisions.preview(directory, draft.id, "after")
    assert load_motion(directory) == original
