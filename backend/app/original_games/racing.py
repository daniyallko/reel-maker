"""Compile an original closed circuit, garage, and driving game assets."""
import math
import random
import re
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageColor, ImageDraw

from .assets import AUDIO_ROLES, audio_asset, image_asset
from .spec import RaceCar, RaceSpec, TrackPoint

RACE_FEATURES = ["throttle", "braking", "steering", "drifting", "gears", "garage", "rivals", "overtaking", "standings", "laps"]
TUNING = {
    "compact": (243, 122, 1.24, .98),
    "touring": (273, 106, 1.03, 1.08),
    "rally": (258, 118, 1.14, 1.19),
    "coupe": (298, 134, .92, .91),
    "utility": (225, 97, .82, 1.24),
}
RACING_BRIEF = re.compile(
    r"\b(?:racing|racers?|car race|rally racing|race cars?|lap times?|drifting|kart race|race (?:in|around) (?:a|the) (?:car|track))\b",
    re.IGNORECASE,
)


def is_racing(request):
    return request.preference == "racing" or (request.preference == "auto" and RACING_BRIEF.search(request.brief) is not None)


def interpolate(a, b, c, d, t):
    return .5 * ((2*b) + (-a+c)*t + (2*a-5*b+4*c-d)*t*t + (-a+3*b-3*c+d)*t*t*t)


def compile_race(design, seed):
    rng = random.Random(seed)
    count = len(design.sectors)
    phase = rng.uniform(-.6, .6)
    anchors = []
    for i, sector in enumerate(design.sectors):
        radius = .16 * design.sectors[i-1].radius + .68 * sector.radius + .16 * design.sectors[(i+1) % count].radius
        radius += rng.uniform(-9, 9)
        angle = math.tau * i / count + phase + rng.uniform(-.065, .065)
        anchors.append((radius * math.cos(angle), radius * math.sin(angle)))
    points = []
    for i in range(count):
        segment = [anchors[j % count] for j in range(i-1, i+3)]
        for step in range(16):
            t = step / 16
            x, y = (round(interpolate(*coordinates, t), 2) for coordinates in zip(*segment, strict=True))
            points.append(TrackPoint(x=x, y=y))

    car_names = [car.name.casefold() for car in design.garage]
    rival_names = [rival.name.casefold() for rival in design.rivals]
    if len(set(car_names)) != len(car_names) or len(set(rival_names)) != len(rival_names):
        raise ValueError("Use a different name for each car and each rival.")
    if len({car.profile for car in design.garage}) < 3:
        raise ValueError("Include at least three different vehicle profiles.")
    garage = []
    for i, idea in enumerate(design.garage):
        speed, acceleration, handling, grip = TUNING[idea.profile]
        garage.append(RaceCar(**idea.model_dump(), asset=f"car_{i}",
                              top_speed=speed + rng.randint(-7, 7), acceleration=acceleration + rng.randint(-5, 5),
                              handling=round(handling + rng.uniform(-.04, .04), 3), grip=round(grip + rng.uniform(-.04, .04), 3)))
    ground, road, shoulder, _ = design.palette
    race = RaceSpec(circuit=design.circuit, laps=design.laps, width=design.width, centerline=points,
                    sectors=design.sectors, garage=garage, rivals=design.rivals, ground=ground, road=road, shoulder=shoulder)
    topology = ["race", [sector.radius // 8 for sector in design.sectors], race.width // 6]
    encounters = ["race", [[sector.surface, sector.radius // 18] for sector in design.sectors],
                  [rival.pace for rival in race.rivals], [car.profile for car in garage], race.laps]
    return race, topology, encounters


BODY = {
    "compact": (40, 72, 15),
    "touring": (47, 93, 11),
    "rally": (44, 78, 7),
    "coupe": (44, 91, 20),
    "utility": (51, 88, 6),
}


def car_art(car, seed):
    rng = random.Random(f"{seed}/{car.asset}")
    image = Image.new("RGBA", (96, 120))
    draw = ImageDraw.Draw(image)
    width, length, radius = BODY[car.profile]
    width += rng.randint(-3, 3)
    length += rng.randint(-3, 3)
    left, top = (96-width)//2, (120-length)//2
    right, bottom = left + width, top + length
    if car.profile == "rally":
        draw.rounded_rectangle((left-6, bottom-8, right+6, bottom+3), 3, fill=car.trim)
    for y in (top+12, bottom-23):
        for x in (left-5, right-3):
            draw.rounded_rectangle((x, y, x+8, y+16), 2, fill="#161d25")
            draw.line((x+2, y+5, x+6, y+5), fill="#56616d", width=2)
    draw.rounded_rectangle((left, top, right, bottom), radius, fill=car.paint, outline="#141d2a", width=3)
    draw.rounded_rectangle((left+7, top+8, right-7, top+27), 4, fill=car.trim)
    draw.rounded_rectangle((left+7, top+28, right-7, bottom-21), 6, fill="#1f394b", outline="#b2d8e9", width=2)
    draw.line((left+11, top+38, right-11, top+38), fill="#6a8b9f", width=2)
    if car.profile == "utility":
        draw.rectangle((left+7, bottom-25, right-7, bottom-8), fill="#474c51", outline=car.trim, width=2)
    else:
        draw.rounded_rectangle((left+10, bottom-20, right-10, bottom-7), 3, fill=car.trim)
    stripe = rng.choice((-1, 1)) * rng.randint(5, 13)
    draw.line((47+stripe, top+7, 47+stripe, top+25), fill="#e9eee4", width=rng.randint(3, 6))
    for x in (left+7, right-13):
        draw.rounded_rectangle((x, top+2, x+6, top+9), 2, fill="#fff0aa")
        draw.rectangle((x, bottom-8, x+6, bottom-4), fill="#f86664")
    return image_asset(car.asset, image, image)


def circuit_art(role, race, seed):
    rng = random.Random(f"{seed}/{role}")
    if role == "tile":
        image = Image.new("RGB", (112, 112), race.road)
        draw = ImageDraw.Draw(image)
        road = ImageColor.getrgb(race.road)
        for _ in range(420):
            x, y = rng.randrange(112), rng.randrange(112)
            delta = rng.randint(-16, 16)
            draw.point((x, y), fill=tuple(max(0, min(255, c + delta)) for c in road))
    else:
        image = Image.new("RGB", (640, 640), race.ground)
        draw = ImageDraw.Draw(image)
        ground = ImageColor.getrgb(race.ground)
        for _ in range(105):
            x, y = rng.randrange(640), rng.randrange(640)
            size = rng.randrange(5, 54)
            delta = rng.randint(-28, 22)
            color = tuple(max(0, min(255, c + delta)) for c in ground)
            draw.ellipse((x, y, x+size, y+size*.7), fill=color)
        for _ in range(60):
            x, y = rng.randrange(640), rng.randrange(640)
            radius = rng.randrange(2, 9)
            draw.ellipse((x, y, x+radius, y+radius), fill=race.shoulder)
    return image_asset(role, image, image)


def compile_race_assets(design, race, seed):
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [pool.submit(car_art, car, seed) for car in race.garage]
        tasks.extend(pool.submit(circuit_art, role, race, seed) for role in ("scenery", "tile"))
        tasks.extend(pool.submit(audio_asset, role, design, seed) for role in AUDIO_ROLES)
        return tuple(zip(*(task.result() for task in tasks), strict=True))
