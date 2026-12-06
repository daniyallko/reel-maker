"""Build self-contained original art and audio with no stock game assets."""
import base64
import hashlib
import io
import math
import random
import wave
from concurrent.futures import ThreadPoolExecutor

import imagehash
import numpy as np
from PIL import Image, ImageColor, ImageDraw

from .spec import Asset, GameDesign

ART_ROLES = ("player", "prop", "creature", "scenery", "tile")
AUDIO_ROLES = ("music", "reward", "danger")
RATE = 12_000


def encoded(role, mime, digest, blob):
    return Asset(role=role, digest=digest, url=f"data:{mime};base64,{base64.b64encode(blob).decode()}")


def shape(draw, layer, x, y, scale=1):
    width, height = layer.width * scale, layer.height * scale
    box = (x, y, x + width, y + height)
    if layer.shape == "ellipse":
        draw.ellipse(box, fill=layer.color)
    elif layer.shape == "rect":
        draw.rounded_rectangle(box, radius=min(5, width / 3, height / 3), fill=layer.color)
    elif layer.shape == "triangle":
        draw.polygon([(x + width / 2, y), (x + width, y + height), (x, y + height)], fill=layer.color)
    elif layer.shape == "diamond":
        draw.polygon([(x + width / 2, y), (x + width, y + height / 2),
                      (x + width / 2, y + height), (x, y + height / 2)], fill=layer.color)
    else:
        draw.line((x, y, x + width, y + height), fill=layer.color, width=3)


def sprite(layers, rng):
    image = Image.new("RGBA", (192, 64))
    offset = [rng.randrange(-3, 4) for _ in layers]
    for frame in range(3):
        canvas = Image.new("RGBA", (64, 64))
        draw = ImageDraw.Draw(canvas)
        for index, layer in enumerate(layers):
            y = layer.y + abs(frame - 1) * (index % 3) + offset[index]
            shape(draw, layer, layer.x + offset[index], y)
        bounds = canvas.getbbox()
        if bounds is None or bounds[2] - bounds[0] < 16 or bounds[3] - bounds[1] < 16:
            raise ValueError("A sprite recipe produced an unreadable silhouette.")
        image.paste(canvas, (64 * frame, 0))
    return image


def scenery(art, rng):
    image = Image.new("RGB", (560, 280), art.sky)
    draw = ImageDraw.Draw(image)
    far = ImageColor.getrgb(art.distance)
    sky = ImageColor.getrgb(art.sky)
    for y in range(280):
        fade = (y / 279) ** 1.5
        draw.line((0, y, 560, y), fill=tuple(round(a + (b-a) * fade) for a, b in zip(sky, far)))
    for _ in range(22):
        x, y, size = rng.randrange(560), rng.randrange(30, 210), rng.randrange(1, 7)
        draw.ellipse((x, y, x + size, y + size), fill=art.accent)
    for x in range(-25, 570, rng.randrange(32, 76)):
        top, width = rng.randrange(110, 240), rng.randrange(24, 110)
        if art.motif in ("bubbles", "clouds", "lanterns"):
            draw.ellipse((x, top, x+width, top+rng.randrange(12, 48)), fill=art.distance, outline=art.accent, width=2)
        elif art.motif in ("arches", "city"):
            draw.rounded_rectangle((x, top, x+width, 299), radius=width // 6, fill=art.distance, outline=art.accent)
            draw.rounded_rectangle((x+8, top+12, x+width-8, 300), radius=width // 8, fill=art.sky)
        else:
            points = [(x, 280), (x+width*.22, top+25), (x+width*.48, top), (x+width*.64, top+14), (x+width, 280)]
            draw.polygon(points, fill=art.distance, outline=art.accent)
            draw.line((x+width*.48, top, x+width*.54, 280), fill=art.ground, width=3)
    return image


def tile_art(art, rng):
    image = Image.new("RGB", (48, 48), art.ground)
    draw = ImageDraw.Draw(image)
    draw.line((0, 3, 48, 3), fill=art.accent, width=3)
    for _ in range(7 + rng.randrange(12)):
        x, y, size = rng.randrange(48), rng.randrange(7, 48), rng.randrange(2, 11)
        draw.line((x, y, x + size, y + rng.randrange(-3, 7)), fill=art.distance, width=2)
    return image


def art_asset(role, design, seed):
    rng = random.Random(f"{seed}/art/{role}")
    art = design.art
    if role == "scenery":
        image = scenery(art, rng)
        frame = image
    elif role == "tile":
        image = tile_art(art, rng)
        frame = image
    else:
        image = sprite(getattr(art, role), rng)
        frame = image.crop((64, 0, 128, 64))
    return image_asset(role, image, frame)


def image_asset(role, image, frame):
    data = io.BytesIO()
    image.save(data, format="PNG", optimize=True)
    digest = hashlib.sha256(image.mode.encode() + str(image.size).encode() + image.tobytes()).hexdigest()
    if frame.mode == "RGBA":
        mask = frame.getchannel("A")
        composite = Image.new("RGB", frame.size, "black")
        composite.paste(frame, mask=mask)
        silhouette = str(imagehash.phash(mask))
    else:
        composite = frame
        silhouette = ""
    fingerprint = {"digest": digest, "role": role, "visual": str(imagehash.phash(composite)), "silhouette": silhouette}
    return encoded(role, "image/png", digest, data.getvalue()), fingerprint


def note(pitch, seconds, instrument, phase):
    t = np.arange(max(2, int(RATE * seconds))) / RATE
    phi = 2 * math.pi * (440 * 2 ** ((pitch - 69) / 12)) * t + phase
    partials = {
        "bell": np.sin(phi) + .34 * np.sin(2.67 * phi) + .14 * np.sin(4.1 * phi),
        "reed": np.sin(phi) + .21 * np.sin(3 * phi) + .1 * np.sin(5 * phi),
        "pluck": np.sin(phi) + .26 * np.sin(2 * phi) + .18 * np.sin(3 * phi),
        "pulse": np.sin(phi) + .3 * np.sin(3 * phi) + .13 * np.sin(5 * phi),
    }
    envelope = np.minimum(1, t / .025) * np.minimum(1, (seconds - t) / .08) * np.exp(-.95 * t / seconds)
    return partials[instrument] * envelope * .46


def audio_asset(role, design, seed):
    rng = random.Random(f"{seed}/audio/{role}")
    score = design.audio
    if role == "music":
        tempo = score.tempo
        pitches = score.notes
        rhythm = [score.rhythm[i % len(score.rhythm)] for i in range(len(pitches))]
        unit = min(30 / tempo, 16 / sum(rhythm))
    else:
        slope = {"ascending": 5, "falling": -4, "spark": 8, "soft": 2}[score.feedback]
        if role == "danger":
            slope = -abs(slope)
        pitches = [rng.randrange(48, 73)]
        for _ in range(rng.randrange(4, 8)):
            pitches.append(max(35, min(89, pitches[-1] + slope * rng.choice((-1, 0, 1, 1)) + rng.randrange(-3, 4))))
        rhythm = [rng.randrange(1, 5) for _ in pitches]
        unit = .055
    chunks = [note(pitch, duration * unit, score.instrument, rng.random() * math.pi)
              for pitch, duration in zip(pitches, rhythm, strict=True)]
    if role == "music":
        chunks = [samples * .66 for samples in chunks]
    samples = np.asarray(np.concatenate(chunks) * 32767, dtype="<i2").tobytes()
    digest = hashlib.sha256(samples).hexdigest()
    blob = io.BytesIO()
    with wave.open(blob, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(samples)
    fingerprint = {
        "digest": digest, "role": role, "phrase": [[b-a, d] for a, b, d in zip(pitches[:-1], pitches[1:], rhythm[1:], strict=True)],
    }
    return encoded(role, "audio/wav", digest, blob.getvalue()), fingerprint


def compile_assets(design: GameDesign, seed: str):
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [pool.submit(art_asset, role, design, seed) for role in ART_ROLES]
        tasks.extend(pool.submit(audio_asset, role, design, seed) for role in AUDIO_ROLES)
        return tuple(zip(*(task.result() for task in tasks), strict=True))
