"""Antigravity perception and screenwriting for the legacy trailer entry point."""
from app.providers.base import ProviderError
from typing import Literal

from pydantic import BaseModel

from app.schemas import CastCredit, EDLSegment, Genre, PerceptionResult, TrailerEDL
from app.studio.antigravity import AntigravityProvider


class TrailerCut(BaseModel):
    asset_id: str
    act: Literal["1", "2", "3"]
    start: float
    end: float
    ken_burns: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"] = "zoom_in"
    title_card: str | None = None
    voiceover: str | None = None


class AntigravityTrailerEDL(BaseModel):
    title: str
    tagline: str
    duration: float
    genre: Genre
    segments: list[TrailerCut]
    cast: list[CastCredit]
    beat_markers: list[float]

    def to_edl(self):
        return TrailerEDL(**{**self.model_dump(exclude={"segments"}),
                            "segments": [EDLSegment(**{**cut.model_dump(), "act": int(cut.act)}) for cut in self.segments]})


class AntigravityTrailerProvider:
    def __init__(self, settings):
        self.provider = AntigravityProvider(settings)

    async def perceive(self, assets, cast, notes, voice_path):
        if voice_path:
            raise ProviderError("Antigravity trailer perception accepts director notes as text.")
        frames = []
        labels = []
        for asset in assets:
            if asset.rejection_reason is not None:
                continue
            picture = asset.perception_path or next(iter(asset.keyframe_paths), None)
            if picture:
                frames.append(picture)
                labels.append(asset.id)
        if not frames:
            raise ProviderError("No source frames are available for Antigravity perception.")
        result = await self.provider.generate(
            "Score these images from 1 to 10 for emotion, lighting, and visual action. Keep the strongest "
            "8 to 10 where available and select one hero. Determine a grounded vibe profile from the images and notes. "
            f"Image IDs in attachment order: {labels}. Cast: {cast}. Director's notes: {notes}.",
            frames, stage="trailer_perception", schema=PerceptionResult,
        )
        return PerceptionResult.model_validate_json(result)

    async def write(self, assets, vibe, cast, genre, notes):
        kept = [asset.id for asset in assets if asset.kept]
        result = await self.provider.generate(
            f"Write a 22-second three-act {genre.value} trailer edit. Use only these asset IDs: {kept}. "
            "Give the cast specific roles and use contiguous times with 8 to 10 cuts. Use beat markers at "
            "0, 3, 6, 11, 14, 17, 20 seconds. Use concise titles and sparse voiceover. "
            f"Cast: {cast}. Vibe: {vibe.model_dump_json()}. Director's notes: {notes}.",
            stage="trailer_write", schema=AntigravityTrailerEDL,
        )
        return AntigravityTrailerEDL.model_validate_json(result).to_edl()
