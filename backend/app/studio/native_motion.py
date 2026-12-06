"""Compile storyboard directions into reusable, deterministic motion graphics."""

import math
import re

from app.studio.motion_recipes import MotionRecipe, VectorLayer
from app.studio.spatial import SpatialObject, SpatialPose, SpatialRecipe, SpatialRibbonPath, SpatialView


def _layer(shape, x, y, width, height, color, **motion):
    return VectorLayer(shape=shape, x=x, y=y, width=width, height=height, color=color, **motion)


def _leaf(action, subject):
    layers = [
        _layer("polygon", .5, .46, .72, .61, "surface", track=subject,
               points=[(0, -1), (.55, -.68), (.89, -.29), (1, .13), (.79, .55), (.45, .8),
                       (0, 1), (-.45, .8), (-.79, .55), (-1, .13), (-.89, -.29), (-.55, -.68)]),
        _layer("line", .5, .52, .59, .008, "accent", angle=90),
    ]
    for y in (.34, .46, .58):
        layers.extend([
            _layer("line", .39, y, .22, .005, "muted", angle=33),
            _layer("line", .61, y, .22, .005, "muted", angle=-33),
        ])
    if re.search(r"sugar|branch|bud|unfurl", action):
        layers.extend([
            _layer("polygon", .50, .48, .075, .065, "accent", motion="move", dy=.27,
                   points=[(-.5,-1),(.5,-1),(1,0),(.5,1),(-.5,1),(-1,0)]),
            _layer("polygon", .68, .65, .22, .12, "accent", motion="grow", delay=.27,
                   points=[(-1,.55),(-.25,-.65),(1,-1),(.58,.57),(-.2,1)]),
            _layer("circle", .72, .34, .05, .045, "ink", motion="move", dy=-.20, delay=.32),
        ])
    elif re.search(r"vein|stem|climb|water", action) and not re.search(r"sunbeam|backlit", action):
        layers.extend([
            _layer("circle", .50, .74, .055, .048, "ink", motion="move", dy=-.35),
            _layer("circle", .50, .50, .05, .044, "accent", motion="move", dx=-.23, dy=-.13, delay=.27),
            _layer("circle", .50, .55, .05, .044, "accent", motion="move", dx=.23, dy=-.13, delay=.34),
        ])
    else:
        layers.extend([
            _layer("arrow", .25, .21, .31, .038, "accent", angle=29, motion="move", dx=.15, dy=.11),
            _layer("ring", .51, .45, .21, .19, "accent", motion="grow", delay=.14),
            _layer("circle", .51, .45, .082, .073, "ink", motion="pulse", delay=.20),
        ])
    return layers


def _chloroplast(action, subject):
    layers = [_layer("rect", .5, .49, .80, .43, "surface", track=subject),
              _layer("rect", .5, .49, .80, .43, "accent", paint="outline")]
    if re.search(r"guard valve|closed pore|stomat", action):
        return [*layers,
                _layer("circle", .44, .49, .29, .27, "accent", motion="move", dx=-.16),
                _layer("circle", .56, .49, .29, .27, "accent", motion="move", dx=.16),
                _layer("circle", .49, .22, .052, .046, "ink", motion="move", dy=.32, delay=.20),
                _layer("circle", .54, .31, .040, .036, "ink", motion="move", dy=.28, delay=.34)]
    assembly = bool(re.search(r"sugar ring|assembly|dock|spokes|stage two", action))
    for y in (.41, .46, .51, .56):
        layers.append(_layer("circle", .34, y, .22, .077, "muted" if assembly else "accent",
                             motion="still" if assembly else "pulse"))
    layers.append(_layer("ring", .68, .50, .22, .19, "accent" if assembly else "muted",
                         motion="pulse" if assembly else "still"))
    if re.search(r"oxygen|sphere splits|splitting water", action):
        layers.extend([
            _layer("circle", .28, .73, .081, .073, "ink", motion="move", dy=-.21),
            _layer("ring", .35, .45, .061, .052, "ink", motion="move", dx=.06, dy=-.24, delay=.27),
            _layer("circle", .38, .48, .045, .039, "accent", motion="move", dx=.20, delay=.36),
        ])
    elif assembly:
        layers.extend([
            _layer("circle", .38, .50, .064, .056, "ink", motion="move", dx=.30),
            _layer("polygon", .68, .50, .12, .106, "accent", motion="grow", delay=.31,
                   points=[(-.5,-1),(.5,-1),(1,0),(.5,1),(-.5,1),(-1,0)]),
        ])
    else:
        for x in (.21, .34, .46):
            layers.append(_layer("arrow", x, .27, .15, .027, "ink", angle=62,
                                 motion="move", dx=.05, dy=.12))
    return layers


def _ribbon_segments(opening, closing):
    def pose(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        return SpatialPose(x=(a[0] + b[0]) / 2, y=(a[1] + b[1]) / 2, z=146,
                           roll=math.degrees(math.atan2(dy, dx)), scale=(math.hypot(dx, dy) + 5) / 82)

    return [SpatialObject(shape="box", width=82, height=13, depth=4, color="cool", material="matte",
                          pose=pose(a, b), end_pose=pose(c, d), start=.08, end=.66,
                          ribbon_path=SpatialRibbonPath(opening=(*a, *b), closing=(*c, *d)))
            for a, b, c, d in zip(opening, opening[1:], closing, closing[1:])]


def _rotor(action, camera, ribbon=None, lit=False):
    hold = bool(re.search(r"motionless|stalled|\bstuck\b|sits still|no rotation", action))
    if ribbon in {"release", "released"}:
        roll_start, roll_end = (0, 385) if ribbon == "release" else (385, 1105)
    else:
        roll_start = 0
        roll_end = 0 if hold or ribbon in {"tighten", "caught"} else 125 if re.search(r"slow|coast|power drops", action) else 470
    close = bool(re.search(r"macro|close.up", camera + " " + action))
    light_sweep = bool(re.search(r"(?:light|beam)\s+sweeps?|sweeping\s+light", action))
    shadow_insert = "rim" in action and bool(re.search(r"deep shadow|dark spoke|camera creep", action))
    snag_close = ribbon == "caught" and bool(re.search(r"snag|pinched", action))
    if shadow_insert or light_sweep or (ribbon in {"tighten", "caught"} and not lit and not snag_close):
        lighting = "shadow"
    else:
        lighting = "worklight" if snag_close or ribbon == "release" else "neutral"
    view = SpatialView(pitch=12, yaw=24 if "cutaway" in camera else -16, zoom=1.24 if close else 1.0)
    ending = view.model_copy(update={"yaw": view.yaw + 13})
    camera_frames = 14
    if shadow_insert:
        view = SpatialView(pitch=1, yaw=-6, zoom=2.78, x=93, y=374)
        ending = SpatialView(pitch=3, yaw=-3, zoom=2.93, x=31, y=212)
        camera_frames = 145
    elif snag_close:
        view = SpatialView(pitch=1, yaw=-5, zoom=2.92, x=-49, y=133)
        ending = view.model_copy(update={"yaw": -2, "x": -71})
        camera_frames = 70
    elif ribbon == "release":
        view = SpatialView(pitch=3, yaw=-7, zoom=2.05, x=-21, y=96)
        ending = view.model_copy(update={"yaw": -4, "x": -53})
        camera_frames = 70
    segments = []
    if ribbon:
        slack = [(-22, -35), (-27, -58), (-9, -77), (17, -72), (34, -47), (75, -6), (122, 36), (166, 51), (214, 42)]
        tight = [(-23, -35), (-30, -58), (-15, -83), (14, -86), (33, -71), (48, -45), (110, -20), (175, 0), (228, 30)]
        open_arc = [(209, 41), (224, 61), (248, 80), (276, 92), (306, 96), (333, 90), (358, 76), (379, 59), (396, 38)]
        settled_arc = [(209, 69), (227, 85), (252, 100), (281, 111), (311, 114), (338, 110), (363, 99), (385, 84), (402, 67)]
        states = {
            "tighten": (slack, tight), "caught": (tight, tight),
            "release": (tight, open_arc), "released": (open_arc, settled_arc),
        }
        segments = _ribbon_segments(*states[ribbon])
    return SpatialRecipe(
        opening=view, ending=ending, camera_frames=camera_frames,
        light_sweep=light_sweep, lighting=lighting,
        objects=[
            SpatialObject(shape="box", width=570, height=26, depth=240, color="muted", pose=SpatialPose(y=198)),
            SpatialObject(shape="box", width=60, height=315, depth=96, color="surface", pose=SpatialPose(y=45, z=-68)),
            SpatialObject(shape="wheel", width=372, height=372, depth=78, color="accent", material="metal",
                          pose=SpatialPose(y=-50, roll=roll_start), end_pose=SpatialPose(y=-50, roll=roll_end),
                          start=.42 if ribbon == "release" else 0, end=1.0 if ribbon in {"release", "released"} else .95,
                          easing="ease_in" if ribbon == "release" else "linear" if ribbon == "released" else "ease_out"),
            SpatialObject(shape="cylinder", width=66, height=66, depth=144, color="brass", material="metal",
                          pose=SpatialPose(y=-50, z=64)),
            *segments,
        ],
    )


def _diagram(kind, subject):
    if kind == "comparison":
        return [
            _layer("rect", .29, .49, .34, .46, "surface", track=subject),
            _layer("rect", .71, .49, .34, .46, "surface"),
            _layer("ring", .29, .49, .18, .16, "muted"),
            _layer("circle", .71, .49, .19, .167, "accent", motion="grow"),
            _layer("arrow", .5, .50, .12, .034, "ink", motion="reveal"),
        ]
    if kind == "inspection":
        return [
            _layer("rect", .50, .49, .62, .39, "surface", track=subject),
            _layer("ring", .50, .49, .36, .31, "muted"),
            _layer("ring", .50, .49, .20, .176, "accent", motion="grow"),
            _layer("line", .50, .49, .30, .008, "ink", motion="rotate", angle=140),
            _layer("circle", .50, .49, .05, .044, "ink"),
        ]
    return [
        _layer("rect", .50, .51, .79, .26, "surface", track=subject),
        _layer("line", .50, .51, .57, .008, "muted"),
        _layer("ring", .24, .51, .09, .08, "muted"),
        _layer("circle", .24, .51, .068, .060, "ink", motion="move", dx=.51),
        _layer("ring", .76, .51, .12, .106, "accent", motion="grow", delay=.30),
    ]


def compile_story_motion(shots):
    """Reuse a subject's visual motif and apply each shot's own action and framing."""
    subjects = {}
    recipes = {}
    spatial = {}
    actions = " ".join(shot["action"].lower() for shot in shots)
    ribbon_story = bool(re.search(r"\b(?:ribbon|strap)\b", actions) and re.search(r"wheel|rotor|axle", actions))
    ribbon_released = False
    lit = False
    for index, shot in enumerate(shots):
        subject = shot.get("subject_id") or f"shot-{index + 1}"
        action = shot["action"].lower()
        camera = shot.get("camera", "").lower()
        identity = subject.lower().replace("_", " ").replace("-", " ")
        if re.search(r"chloroplast|thylakoid|stomat", identity):
            kind = "chloroplast"
        elif re.search(r"\bleaf\b", identity):
            kind = "leaf"
        elif re.search(r"chloroplast|thylakoid|guard valve", action):
            kind = "chloroplast"
        elif re.search(r"\bleaf\b|midrib", action):
            kind = "leaf"
        elif (re.search(r"wheel|rotor|gear|flywheel", identity + " " + action)
              or (ribbon_story and re.search(r"ribbon|strap|rim|spoke|hub|axle", action))):
            kind = "mechanism"
        elif re.search(r"comparison|versus|contrast|split.screen|side.by.side", camera + " " + action):
            kind = "comparison"
        elif re.search(r"cutaway|macro|close.up|component", camera):
            kind = "inspection"
        else:
            kind = "flow"
        if kind in {"leaf", "chloroplast", "mechanism"} or subject in subjects:
            kind = subjects.setdefault(subject, kind)
        if kind == "mechanism":
            ribbon = None
            if ribbon_story:
                if re.search(r"(?:slips?|comes?|pulls?)\s+(?:off|free)|loosens?|releases?|frees?\s+the\s+wheel", action):
                    ribbon, ribbon_released = "release", True
                elif ribbon_released or re.search(r"settle[sd]?\b.*\barc\b", action):
                    ribbon, ribbon_released = "released", True
                elif re.search(r"draws taut|pulls tight|tightens", action):
                    ribbon = "tighten"
                else:
                    ribbon = "caught"
            spatial[index] = _rotor(action, camera, ribbon, lit=lit)
            lit |= spatial[index].light_sweep
            continue
        track = subject[:32]
        if kind == "leaf":
            layers = _leaf(action, track)
        elif kind == "chloroplast":
            layers = _chloroplast(action, track)
        else:
            layers = _diagram(kind, track)
        recipes[index] = MotionRecipe(layers=layers, fast=True, framing=1.13 if "macro" in camera else 1.0)
    return recipes, spatial
