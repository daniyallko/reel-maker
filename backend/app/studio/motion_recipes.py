"""Render model-authored vector scenes without a second model call per shot."""
from typing import Literal

from pydantic import BaseModel, Field

from app.studio.cinematic import inline_script_json


class VectorLayer(BaseModel):
    shape: Literal["circle", "rect", "line", "ring", "text", "polygon", "gear", "arrow", "bar", "arc"]
    x: float = Field(ge=0.06, le=0.94)
    y: float = Field(ge=0.07, le=0.91)
    width: float = Field(default=0.15, gt=0, le=1)
    height: float = Field(default=0.15, ge=0, le=1)
    color: Literal["ink", "accent", "muted", "surface"] = "accent"
    motion: Literal["still", "move", "reveal", "grow", "rotate", "pulse"] = "still"
    dx: float = Field(default=0, ge=-0.8, le=0.8)
    dy: float = Field(default=0, ge=-0.8, le=0.8)
    angle: float = Field(default=0, ge=-360, le=360)
    delay: float = Field(default=0, ge=0, le=0.80)
    label: str = Field(default="", max_length=36)
    track: str = Field(default="", max_length=32)
    teeth: int = Field(default=12, ge=5, le=32)
    paint: Literal["auto", "fill", "outline"] = "auto"
    points: list[tuple[float, float]] = Field(default_factory=list, max_length=12)


class MotionRecipe(BaseModel):
    layers: list[VectorLayer] = Field(min_length=3, max_length=16)
    fast: bool = False
    framing: float = Field(default=1, ge=.85, le=1.18)


def match_cut_offsets(previous: MotionRecipe | None, current: MotionRecipe) -> dict[int, tuple[float, float]]:
    if not previous:
        return {}
    subjects = {(layer.shape, (layer.track or layer.label).casefold()): layer for layer in previous.layers
                if layer.track or layer.label and layer.shape in {"circle", "ring", "polygon", "gear"}}
    offsets = {}
    for index, layer in enumerate(current.layers):
        before = subjects.get((layer.shape, (layer.track or layer.label).casefold()))
        if not before:
            continue
        prior_x = before.x + (before.dx if before.motion == "move" else 0)
        prior_y = before.y + (before.dy if before.motion == "move" else 0)
        dx, dy = prior_x - layer.x, prior_y - layer.y
        # Preserve intentionally different framing and bridge close positions for the same subject.
        if 0 < dx * dx + dy * dy <= 0.25 ** 2:
            for sibling, item in enumerate(current.layers):
                if item.x == layer.x and item.y == layer.y:
                    offsets[sibling] = dx, dy
    return offsets


def recipe_body(recipe: MotionRecipe, previous: MotionRecipe | None = None) -> str:
    offsets = match_cut_offsets(previous, recipe)
    layers = inline_script_json([{**layer.model_dump(), "entry": offsets.get(index, (0, 0))}
                                for index, layer in enumerate(recipe.layers)])
    clock = ("clamp((localT - layer.delay * Math.min(duration * .45, 1.4)) / Math.min(.65, duration * .55), 0, 1)"
             if recipe.fast else "clamp((u - layer.delay) / Math.max(0.15, 0.76 - layer.delay), 0, 1)")
    framing = f"{recipe.framing} * (1 + .028 * u)" if recipe.fast else str(recipe.framing)
    return f"""
const layers = {layers};
const u = clamp(localT / duration, 0, 1);
const area = {{ left: 84, top: 375, width: 912, height: 1045 }};
const labels = [];
ctx.save();
const framing = {framing};
ctx.translate(540, 897.5);
ctx.scale(framing, framing);
ctx.translate(-540, -897.5);
for (const layer of layers) {{
  const progress = {clock};
  const eased = easeInOutCubic(progress);
  const width = area.width * layer.width;
  const height = area.height * layer.height;
  const match = 1 - easeInOutCubic(clamp(u / 0.15, 0, 1));
  const x = area.left + area.width * (layer.x + layer.entry[0] * match + (layer.motion === 'move' ? layer.dx * eased : 0));
  const y = area.top + area.height * (layer.y + layer.entry[1] * match + (layer.motion === 'move' ? layer.dy * eased : 0));
  const grow = layer.motion === 'grow' ? 0.24 + 0.76 * easeOutCubic(progress) : 1;
  const pulse = layer.motion === 'pulse' ? 1 + 0.07 * Math.sin(progress * Math.PI * 4) : 1;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(layer.angle * Math.PI / 180 * (layer.motion === 'rotate' ? eased : 1));
  ctx.scale(grow * pulse, grow * pulse);
  ctx.globalAlpha = layer.motion === 'reveal' ? 0.46 + 0.54 * easeOutCubic(progress) : 1;
  if (layer.shape === 'rect' && layer.color === 'surface' && !layer.label && layer.width > 0.75) ctx.globalAlpha *= 0.45;
  ctx.fillStyle = P[layer.color];
  ctx.strokeStyle = P[layer.color];
  ctx.lineWidth = Math.max(5, Math.min(13, height / 4));
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.beginPath();
  if (layer.shape === 'line') {{
    ctx.moveTo(-width/2, 0); ctx.lineTo(width/2, 0); ctx.stroke();
  }} else if (layer.shape === 'arrow') {{
    const end = width / 2;
    const head = Math.min(width / 3, Math.max(14, height / 2));
    ctx.moveTo(-end, 0); ctx.lineTo(end, 0);
    ctx.lineTo(end - head, -head / 2);
    ctx.moveTo(end, 0); ctx.lineTo(end - head, head / 2); ctx.stroke();
  }} else if (layer.shape === 'gear') {{
    for (let index = 0; index < layer.teeth * 4; index++) {{
      const angle = (index / (layer.teeth * 4)) * Math.PI * 2;
      const radius = index % 4 === 0 || index % 4 === 3 ? 0.8 : 1;
      const px = Math.cos(angle) * width / 2 * radius;
      const py = Math.sin(angle) * height / 2 * radius;
      if (index === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }}
    ctx.closePath(); ctx.stroke();
    ctx.beginPath();
    ctx.ellipse(0, 0, width * 0.13, height * 0.13, 0, 0, Math.PI * 2);
    ctx.stroke();
  }} else if (layer.shape === 'arc') {{
    const sweep = layer.motion === 'reveal' ? eased : 1;
    ctx.ellipse(0, 0, width/2, height/2, 0, -Math.PI/2, -Math.PI/2 + sweep * Math.PI * 1.65);
    ctx.stroke();
  }} else if (layer.shape === 'circle' || layer.shape === 'ring') {{
    ctx.ellipse(0, 0, width/2, height/2, 0, 0, Math.PI * 2);
    if (layer.shape === 'ring') ctx.stroke();
    else ctx.fill();
  }} else if (layer.shape === 'polygon') {{
    const points = layer.points.length >= 3 ? layer.points : [[-1, 0.2], [-0.5, 1], [0.6, 1], [1, 0.2], [0.55, -0.65], [-0.6, -0.65]];
    for (const [i, point] of points.entries()) {{
      const px = clamp(point[0], -1, 1) * width/2;
      const py = clamp(point[1], -1, 1) * height/2;
      if (i) ctx.lineTo(px, py);
      else ctx.moveTo(px, py);
    }}
    ctx.closePath();
    ctx.fill();
  }} else if (layer.shape === 'bar') {{
    const amount = layer.motion === 'reveal' ? Math.max(0.02, eased) : 1;
    ctx.fillRect(-width/2, -height/2, width * amount, height);
  }} else if (layer.shape === 'rect') {{
    roundRectPath(ctx, -width/2, -height/2, width, height, Math.min(24, width/4, height/4));
    if (layer.paint === 'outline' || (layer.paint === 'auto' && layer.color === 'ink' && layer.width > 0.25)) {{
      const alpha = ctx.globalAlpha;
      ctx.globalAlpha = alpha * 0.12;
      ctx.fill();
      ctx.globalAlpha = alpha * 0.65;
      ctx.stroke();
    }} else {{
      ctx.fill();
    }}
  }}
  if (layer.label && (layer.shape === 'text' || width >= 92 || /[0-9]/.test(layer.label))) {{
    labels.push({{ text: layer.label, x, y, width, height, shape: layer.shape, opacity: ctx.globalAlpha }});
  }}
  ctx.restore();
}}
const placed = [];
ctx.save();
ctx.font = '650 34px system-ui, sans-serif';
ctx.textAlign = 'center';
ctx.textBaseline = 'middle';
for (const label of labels) {{
  const pillWidth = Math.min(360, Math.max(96, ctx.measureText(label.text).width + 24));
  const half = pillWidth / 2;
  const candidates = label.shape === 'text'
    ? [[label.x, label.y], [label.x, label.y - 51], [label.x, label.y + 51]]
    : [[label.x, label.y - label.height / 2 - 29],
       [label.x, label.y + label.height / 2 + 29],
       [label.x + label.width / 2 + half + 8, label.y],
       [label.x - label.width / 2 - half - 8, label.y]];
  for (const [cx, cy] of candidates) {{
    const x = clamp(cx, area.left + half, area.left + area.width - half);
    const y = clamp(cy, area.top + 24, area.top + area.height - 24);
    if (placed.some(p => Math.abs(p.x - x) < p.half + half + 9 && Math.abs(p.y - y) < 50)) continue;
    placed.push({{x, y, half}});
    ctx.globalAlpha = label.opacity;
    ctx.fillStyle = P.bg;
    ctx.beginPath();
    roundRectPath(ctx, x - half, y - 22, pillWidth, 44, 9);
    ctx.fill();
    ctx.fillStyle = P.ink;
    ctx.fillText(label.text, x, y + 1, pillWidth - 20);
    break;
  }}
}}
ctx.restore();
ctx.restore();
"""


LAYER_RECIPE_INSTRUCTIONS = (
    "Draw the recurring subject using several layers and consistent proportions. Layers are drawn back to front. "
    "Each layer has shape circle, ring, rect, line, polygon, text, gear, arrow, bar, or arc; normalized center x and y (0.1–0.9); "
    "width and height fractions; color ink, accent, muted, or surface; motion still, move, reveal, grow, "
    "rotate, or pulse; dx and dy displacements for move; angle in degrees for line slope or rotation; "
    "and optional delay (0–0.8) and label. Polygon points are pairs relative to its center from -1 to 1. "
    "Use gear for toothed mechanisms (optional teeth count), arrow for directed action, and bar or arc for reveals. "
    "Use optional paint outline for large panels over other shapes. Keep filled panels behind their subjects. "
    "Give a recurring subject the same optional track identifier so neighboring scenes preserve its identity. "
    "Keep circles at about 0.87 times their width fraction for height. Match action and reaction with delays. "
    "Use a few readable labels and animate the visible subject, with at least one move, grow or rotate. "
)

RECIPE_PROMPT = (
    "For shots you can draw with vectors, add motion_recipe with a layers array of 3–16 purposeful layers. "
    + LAYER_RECIPE_INSTRUCTIONS + "Omit motion_recipe when the shot genuinely needs custom illustration. "
)
