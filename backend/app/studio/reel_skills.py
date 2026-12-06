"""Select and inline approved skills for the headless Antigravity worker."""
from pathlib import Path

SKILL_ROOT = Path(__file__).with_name("skills")
STAGE_SKILLS = {
    "brief": ("reel-brief",),
    "research": ("reel-research",),
    "plan": ("reel-story", "reel-motion", "reel-voice-score"),
    "claim_review": ("reel-fact-check",),
    "motion": ("reel-motion",),
    "voice_repair": ("reel-voice-score",),
    "visual_review": ("reel-review",),
    "export_review": ("reel-review",),
    "game_arcade_design": ("game-maker", "game-world-building", "game-mechanics", "game-level-design", "game-polish", "game-playtest"),
    "game_improve": ("game-maker", "game-mechanics", "game-playtest"),
    "game_race_design": ("original-racing",),
    "game_scenario_design": ("original-scenario",),
    "game_original_design": ("game-maker", "original-world", "original-mechanics", "original-level-design", "original-assets", "game-playtest"),
}


def skilled_prompt(stage: str, prompt: str) -> str:
    names = STAGE_SKILLS.get("motion" if stage.startswith("motion_") else stage, ())
    if not names:
        return prompt
    instructions = []
    for name in names:
        document = (SKILL_ROOT / name / "SKILL.md").read_text(encoding="utf-8")
        _, separator, body = document.removeprefix("---\n").partition("\n---\n")
        if not separator or not body.strip():
            raise RuntimeError(f"Studio skill {name} is missing its instructions.")
        instructions.append(f"## {name}\n{body.strip()}")
    return "\n\n".join(["Follow these studio skills for this task.", *instructions, "## Task and inputs", prompt])
