"""Compile bounded scene geometry to seekable, self-contained CSS 3D."""
from typing import Annotated, Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, model_validator

from app.studio.cinematic import inline_script_json


class SpatialPose(BaseModel):
    x: float = Field(default=0, ge=-480, le=480)
    y: float = Field(default=0, ge=-500, le=500)
    z: float = Field(default=0, ge=-420, le=360)
    pitch: float = Field(default=0, ge=-180, le=180)
    yaw: float = Field(default=0, ge=-180, le=180)
    roll: float = Field(default=0, ge=-2160, le=2160)
    scale: float = Field(default=1, ge=0.1, le=2)


ScreenCoordinate = Annotated[float, Field(ge=-480, le=480)]


class SpatialRibbonPath(BaseModel):
    opening: tuple[ScreenCoordinate, ScreenCoordinate, ScreenCoordinate, ScreenCoordinate]
    closing: tuple[ScreenCoordinate, ScreenCoordinate, ScreenCoordinate, ScreenCoordinate]


class SpatialObject(BaseModel):
    shape: Literal["box", "cylinder", "wheel"]
    width: int = Field(ge=12, le=690)
    height: int = Field(ge=12, le=690)
    depth: int = Field(ge=4, le=450)
    color: Literal["accent", "ink", "muted", "surface", "cool", "brass"] = "accent"
    material: Literal["metal", "matte", "emissive"] = "matte"
    pose: SpatialPose = Field(default_factory=SpatialPose)
    end_pose: SpatialPose | None = None
    ribbon_path: SpatialRibbonPath | None = None
    start: float = Field(default=0, ge=0, le=0.9)
    end: float = Field(default=1, gt=0, le=1)
    start_event: str = Field(default="", max_length=40)
    end_event: str = Field(default="", max_length=40)
    easing: Literal["smooth", "linear", "ease_out", "ease_in"] = "smooth"

    @model_validator(mode="after")
    def increasing_interval(self):
        if self.end - self.start < 0.05:
            raise ValueError("Allow at least 5% of the shot for each object's motion.")
        return self


class SpatialView(BaseModel):
    pitch: float = Field(default=10, ge=-34, le=34)
    yaw: float = Field(default=-16, ge=-50, le=50)
    zoom: float = Field(default=1, ge=0.64, le=3.2)
    x: float = Field(default=0, ge=-230, le=230)
    y: float = Field(default=0, ge=-250, le=470)


class SpatialSignal(BaseModel):
    label: str = Field(min_length=1, max_length=26)
    opening: float = Field(ge=0, le=1)
    ending: float = Field(ge=0, le=1)
    color: Literal["accent", "ink", "muted"] = "accent"
    easing: Literal["smooth", "linear", "ease_out", "ease_in"] = "smooth"

    @model_validator(mode="after")
    def qualitative_label(self):
        if any(character.isdigit() for character in self.label):
            raise ValueError("Use a qualitative signal label without a numerical claim.")
        return self


class SpatialRecipe(BaseModel):
    objects: list[SpatialObject] = Field(min_length=2, max_length=14)
    opening: SpatialView = Field(default_factory=SpatialView)
    ending: SpatialView = Field(default_factory=SpatialView)
    signals: list[SpatialSignal] = Field(default_factory=list, max_length=2)
    camera_frames: int | None = Field(default=None, ge=4, le=450)
    light_sweep: bool = False
    lighting: Literal["neutral", "shadow", "worklight"] = "neutral"

    @model_validator(mode="after")
    def visible_motion(self):
        if self.opening == self.ending and not any(obj.end_pose is not None and obj.end_pose != obj.pose for obj in self.objects):
            raise ValueError("A spatial shot needs a visible object or camera move.")
        return self


SPATIAL_PROMPT = (
    "Use spatial_recipe for physical mechanisms, products, objects, and depth comparisons. "
    "Build the actual subject from 2–14 box, cylinder, or wheel objects. Reuse the same geometry, dimensions, "
    "colors and relative positions across shots of the same subject. The scene origin is the middle of the "
    "portrait picture area, x right, y down, z toward the viewer; width, height and depth are pixels. "
    "Cylinders are circular along Z and use width for diameter. Object poses set x, y, z, pitch, yaw, roll "
    "(degrees) and scale. Give moving parts a full end_pose and align their start/end fractions to the spoken action. "
    "Use opening and ending camera views for purposeful orbit, dolly or focus shift. Set camera_frames around 8–15 "
    "for a quick reframe and use more frames when the camera reveals information along its path. Objects may use "
    "start_event and end_event with a declared shot event ID for synchronized action. Keep geometry mostly within "
    "x ±400 and y ±430 after perspective. Favor one clear silhouette and related moving parts; avoid stacked "
    "abstract blocks unless they explain the actual idea. Optional signals are qualitative movement indicators "
    "with label, opening and ending levels between zero and one and a color. Use them only to answer the story's "
    "question, without numbers or invented data. Use motion_recipe for precise data, interface text "
    "or flat diagrams that need exact labels. Choose one recipe per shot. "
)

CSS = """
#reel-picture { position: absolute; inset: 0; }
#reel-spatial { position: absolute; inset: 340px 0 410px; overflow: hidden; pointer-events: none;
  background: radial-gradient(ellipse at 61% 41%, var(--sp-halo), transparent 61%); }
#reel-spatial [data-spatial-lens] { position: absolute; inset: 0; perspective: 1480px; perspective-origin: 50% 50%; }
#reel-spatial [data-spatial-world], #reel-spatial .sp-object { position: absolute; left: 50%; top: 50%;
  width: 0; height: 0; transform-style: preserve-3d; }
#reel-spatial .sp-face { position: absolute; box-sizing: border-box; backface-visibility: hidden; }
#reel-spatial[data-light-sweep]::after { content: ''; position: absolute; inset: 0; pointer-events: none;
  background: linear-gradient(118deg, transparent 38%, #ffe8b24d 48%, #fff4d779 50%, #ffe8b24d 52%, transparent 62%);
  mask-image: radial-gradient(ellipse 75% 57% at center, #000 42%, transparent 96%);
  transform: translateX(var(--beam-offset, -100%)); mix-blend-mode: screen; }
#reel-spatial [data-spatial-signals] { position: absolute; inset: auto 85px 39px; display: flex; gap: 60px; }
#reel-spatial .sp-signal { flex: 1; color: var(--signal-label); font: 600 30px system-ui,sans-serif; }
#reel-spatial .sp-track { height: 5px; margin-top: 15px; background: var(--signal-track); }
#reel-spatial .sp-level { height: 100%; transform-origin: left center; background: var(--signal-color); }
"""

SCRIPT = """
(() => {
const shots = SHOT_DATA;
const palette = PALETTE_DATA;
const stage = document.getElementById('reel-spatial');
const lens = stage.firstElementChild;
const world = lens.firstElementChild;
const signals = stage.lastElementChild;
let loaded = -1;
let meshes = [];
let levels = [];
const mix = (a, b, u) => a + (b - a) * u;
const unit = (x) => Math.max(0, Math.min(1, x));
function ease(x, kind) {
  const u = unit(x);
  if (kind === 'linear') return u;
  if (kind === 'ease_in') return u * u;
  if (kind === 'ease_out') return 1 - (1 - u) ** 3;
  return u * u * (3 - 2 * u);
}
function shade(hex, value) {
  const target = value > 0 ? 255 : 0;
  return '#' + [1, 3, 5].map(i =>
    Math.round(mix(parseInt(hex.slice(i, i + 2), 16), target, Math.abs(value))).toString(16).padStart(2, '0')
  ).join('');
}
function face(node, w, h, transform, finish, round = false) {
  const part = document.createElement('div');
  part.className = 'sp-face';
  Object.assign(part.style, {
    width: w + 'px', height: h + 'px', left: -w / 2 + 'px', top: -h / 2 + 'px',
    transform, background: finish, borderRadius: round ? '50%' : '',
  });
  node.append(part);
}
function surface(color, light, material) {
  if (material === 'emissive') return shade(color, .38);
  if (material === 'matte') return shade(color, light * .78);
  return `linear-gradient(150deg, ${shade(color, light + .28)}, ${shade(color, light)} 55%, ${shade(color, light - .19)})`;
}
function solid(spec, colors) {
  const obj = document.createElement('div');
  obj.className = 'sp-object';
  obj.dataset.spatialShape = spec.shape;
  const w = spec.width, h = spec.height, d = spec.depth;
  const c = colors[spec.color];
  const finish = (light) => surface(c, light, spec.material);
  if (spec.shape === 'box') {
    face(obj, w, h, `translateZ(${d / 2}px)`, finish(.05));
    face(obj, w, h, `rotateY(180deg) translateZ(${d / 2}px)`, finish(-.24));
    face(obj, d, h, `rotateY(90deg) translateZ(${w / 2}px)`, finish(-.32));
    face(obj, d, h, `rotateY(-90deg) translateZ(${w / 2}px)`, finish(-.10));
    face(obj, w, d, `rotateX(90deg) translateZ(${h / 2}px)`, finish(.25));
    face(obj, w, d, `rotateX(-90deg) translateZ(${h / 2}px)`, finish(-.32));
  } else {
    const sides = 20;
    const step = Math.PI / sides;
    const radius = w / 2;
    const apothem = Math.cos(step) * radius;
    const sideWidth = Math.sin(step) * w + 1;
    for (let i = 0; i < sides; i++) {
      const turn = (i + 0.5) * 2 * Math.PI / sides;
      face(obj, sideWidth, d, `rotateZ(${turn}rad) translateY(${-apothem}px) rotateX(90deg)`,
        finish(Math.cos(turn + .65) * .27 - .06));
    }
    const cap = spec.shape === 'wheel' ?
      `radial-gradient(circle closest-side, ${shade(c,.48)} 0 9%, ${shade(c,-.66)} 10% 16%, transparent 17% 70%, ${shade(c,.31)} 71% 74%, ${shade(c,-.23)} 75% 91%, ${shade(c,.10)} 92%),
       conic-gradient(${shade(c,.77)} 0 8deg, transparent 8deg),
       repeating-conic-gradient(from -3deg, ${shade(c,.32)} 0 8deg, ${shade(c,-.50)} 8deg 51deg, ${shade(c,-.25)} 51deg 60deg)` :
      `radial-gradient(circle at 36% 24%, ${shade(c,.27)}, ${c} 57%, ${shade(c,-.27)})`;
    face(obj, w, w, `translateZ(${d / 2}px)`, cap, true);
    face(obj, w, w, `rotateY(180deg) translateZ(${d / 2}px)`, cap, true);
  }
  return obj;
}
function signal(spec) {
  const item = document.createElement('div');
  const track = document.createElement('div');
  const level = document.createElement('div');
  item.className = 'sp-signal';
  track.className = 'sp-track';
  level.className = 'sp-level';
  item.textContent = spec.label;
  item.style.setProperty('--signal-color', palette[spec.color]);
  track.append(level);
  item.append(track);
  signals.append(item);
  return level;
}
const previous = window.seekTo;
window.seekTo = (time) => {
  const out = previous(time);
  const index = shots.findIndex((shot, idx) => time < shot.end || idx === shots.length - 1);
  const shot = shots[index];
  if (index !== loaded) {
    loaded = index;
    stage.hidden = !shot?.recipe;
    world.replaceChildren();
    meshes = shot?.recipe?.objects.map(spec => solid(spec, palette)) || [];
    world.append(...meshes);
    signals.replaceChildren();
    levels = shot?.recipe?.signals.map(signal) || [];
    const light = {shadow: 'brightness(.54)', worklight: 'brightness(1.12)'}[shot?.recipe?.lighting];
    lens.style.filter = [shot?.filter, light].filter(Boolean).join(' ');
    stage.toggleAttribute('data-light-sweep', !!shot?.recipe?.light_sweep);
  }
  if (!shot?.recipe) return out;
  const progress = unit((time - shot.start) / (shot.end - shot.start));
  if (shot.recipe.light_sweep) stage.style.setProperty('--beam-offset', `${mix(-72, 72, progress)}%`);
  const cameraSpan = shot.recipe.camera_frames ? shot.recipe.camera_frames / ((shot.end - shot.start) * 30) : 1;
  const v = ease(progress / cameraSpan, 'smooth');
  const { opening, ending, objects } = shot.recipe;
  const view = (k) => mix(opening[k], ending[k], v);
  const cam = shot.treatment;
  const e = ease(progress, cam.easing);
  const key = (k) => mix(cam.opening[k], cam.ending[k], e);
  const zoom = view('zoom') * key('zoom');
  lens.style.perspective = zoom >= 2 ? '4250px' : '';
  const x = view('x') + key('pan_x') * 1080 + (.5 - key('focus_x')) * 1080 * (zoom - 1);
  const y = view('y') + key('pan_y') * 1920 + (.5 - key('focus_y')) * 1920 * (zoom - 1);
  world.style.transform = `translate3d(${x}px,${y}px,0) scale(${zoom}) rotateX(${view('pitch')}deg) rotateY(${view('yaw')}deg)`;
  for (const [i, item] of objects.entries()) {
    const start = shot.events[item.start_event] ?? item.start;
    const end = shot.events[item.end_event] ?? item.end;
    const u = ease((progress - start) / Math.max(.001, end - start), item.easing);
    const p = (k) => mix(item.pose[k], (item.end_pose || item.pose)[k], u);
    if (item.ribbon_path) {
      const [x1, y1, x2, y2] = item.ribbon_path.opening.map((value, j) => mix(value, item.ribbon_path.closing[j], u));
      const dx = x2 - x1, dy = y2 - y1;
      meshes[i].style.transform = `translate3d(${(x1+x2)/2}px,${(y1+y2)/2}px,${p('z')}px)
        rotateZ(${Math.atan2(dy, dx)}rad) scaleX(${(Math.hypot(dx, dy)+9)/item.width})`;
    } else {
      meshes[i].style.transform = `translate3d(${p('x')}px,${p('y')}px,${p('z')}px)
        rotateX(${p('pitch')}deg) rotateY(${p('yaw')}deg) rotateZ(${p('roll')}deg) scale(${p('scale')})`;
    }
  }
  for (const [i, item] of shot.recipe.signals.entries()) {
    const u = ease(progress, item.easing);
    levels[i].style.transform = `scaleX(${mix(item.opening, item.ending, u)})`;
  }
  return out;
};
stage.style.setProperty('--sp-halo', shade(palette.surface, .16) + '67');
signals.style.setProperty('--signal-label', palette.ink);
signals.style.setProperty('--signal-track', shade(palette.surface, -.2));
window.seekTo(0);
})();
"""


def inject_spatial_stage(html: str, shots: list[dict], palette: dict[str, str]) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for old in soup.select("#reel-spatial, [data-spatial-runtime]"):
        old.decompose()
    if picture := soup.find(id="reel-picture"):
        picture.unwrap()
    if not any(shot["recipe"] for shot in shots):
        return str(soup)
    canvas = soup.find("canvas", id="stage")
    if not canvas:
        raise ValueError("The spatial stage requires the directed picture canvas.")
    picture = soup.new_tag("div", id="reel-picture")
    canvas.wrap(picture)
    stage = soup.new_tag("div", id="reel-spatial", attrs={"aria-hidden": "true", "hidden": ""})
    lens = soup.new_tag("div", attrs={"data-spatial-lens": ""})
    lens.append(soup.new_tag("div", attrs={"data-spatial-world": ""}))
    stage.append(lens)
    stage.append(soup.new_tag("div", attrs={"data-spatial-signals": ""}))
    picture.append(stage)
    style = soup.new_tag("style", attrs={"data-spatial-runtime": ""})
    style.string = CSS
    (soup.head or soup).append(style)
    runtime = soup.new_tag("script", attrs={"data-spatial-runtime": ""})
    colors = {"cool": "#3981db", "brass": "#b88a43", **palette}
    runtime.string = SCRIPT.replace("SHOT_DATA", inline_script_json(shots)).replace("PALETTE_DATA", inline_script_json(colors))
    (soup.body or soup).append(runtime)
    return str(soup)
