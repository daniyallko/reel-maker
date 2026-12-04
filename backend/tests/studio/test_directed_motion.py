from unittest.mock import AsyncMock

import pytest

from app.studio.eclipse import eclipse_board
from app.studio.motion import fallback_motion_html, generate_motion_html
from app.studio.renderer import write_ass_captions
from app.studio.sources import ingest_text




def test_eclipse_draft_repair_preserves_subject():
    brief = ingest_text("Solar eclipse")
    board = eclipse_board(brief.citations, "deep_dive", "Fenrir")
    html = fallback_motion_html(board, [])
    assert "earth(" in html and "PARTIAL" in html and "TOTAL" in html
