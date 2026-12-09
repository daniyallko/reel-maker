/**
 * Shared standalone craft helpers for Prompt Arcade HTML5 builds.
 * Load via classic <script src="../kit/runtime-kit.js"></script> (inlines cleanly via bundler).
 */
(function (global) {
function safeStorage(namespace = "arcade") {
  const memory = new Map();
  let backing = null;
  try {
    backing = globalThis.localStorage;
    if (backing) {
      const probe = `__probe_${namespace}`;
      backing.setItem(probe, "1");
      backing.removeItem(probe);
    }
  } catch {
    backing = null;
  }
  return {
    get(key, fallback = null) {
      const full = `${namespace}:${key}`;
      if (backing) {
        try {
          const raw = backing.getItem(full);
          return raw === null ? fallback : JSON.parse(raw);
        } catch { /* fall through to memory */ }
      }
      return memory.has(full) ? memory.get(full) : fallback;
    },
    set(key, value) {
      const full = `${namespace}:${key}`;
      memory.set(full, value);
      if (backing) {
        try {
          backing.setItem(full, JSON.stringify(value));
        } catch { /* opaque sandbox origin falls back cleanly */ }
      }
    },
  };
}

function createLoop({ fixedDt = 1 / 60, maxFrameDt = 0.05, update, render }) {
  let raf = 0;
  let running = false;
  let last = 0;
  let acc = 0;
  let fps = 60;
  let frames = 0;
  let fpsTimer = 0;

  function tick(now) {
    if (!running) return;
    const rawDt = last ? Math.max(0, (now - last) / 1000) : fixedDt;
    last = now;
    const dt = Math.min(maxFrameDt, rawDt);
    acc += dt;
    while (acc >= fixedDt) {
      update(fixedDt);
      acc -= fixedDt;
    }
    render(acc / fixedDt);
    frames += 1;
    fpsTimer += rawDt;
    if (fpsTimer >= 0.5) {
      fps = Math.round(frames / fpsTimer);
      frames = 0;
      fpsTimer = 0;
    }
    raf = requestAnimationFrame(tick);
  }

  return {
    start() {
      if (running) return;
      running = true;
      last = performance.now();
      raf = requestAnimationFrame(tick);
    },
    stop() {
      running = false;
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
    },
    getFps() {
      return fps;
    },
  };
}

function createAudioEngine({ bpm = 122, volume: initialVolume = 65, scale = [261.63, 293.66, 329.63, 392.0, 440.0, 523.25] } = {}) {
  let ctx = null;
  let master = null;
  let muted = false;
  let volume = Math.max(0, Math.min(100, Number(initialVolume) || 0));
  let musicPlaying = false;
  let musicTimer = 0;
  let step = 0;

  function masterLevel() {
    return muted ? 0 : (volume / 100) * 0.45;
  }

  function ensure() {
    if (muted) return null;
    if (!ctx) {
      const AudioCtx = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!AudioCtx) return null;
      ctx = new AudioCtx();
      master = ctx.createGain();
      master.gain.value = masterLevel();
      master.connect(ctx.destination);
    }
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    return ctx;
  }

  function tone(freq, duration = 0.12, type = "triangle", gainPeak = 0.18, slideTo = null) {
    const audio = ensure();
    if (!audio || !master) return;
    const t = audio.currentTime;
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(Math.max(40, freq), t);
    if (slideTo) osc.frequency.exponentialRampToValueAtTime(Math.max(40, slideTo), t + duration);
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.linearRampToValueAtTime(gainPeak, t + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + duration);
    osc.connect(gain);
    gain.connect(master);
    osc.start(t);
    osc.stop(t + duration + 0.02);
  }

  function noise(duration = 0.14, gainPeak = 0.16, filterFreq = 900) {
    const audio = ensure();
    if (!audio || !master) return;
    const len = Math.max(1, Math.floor(audio.sampleRate * duration));
    const buf = audio.createBuffer(1, len, audio.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) data[i] = (Math.random() * 2 - 1) * Math.exp((-i / len) * 4);
    const src = audio.createBufferSource();
    src.buffer = buf;
    const filter = audio.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.value = filterFreq;
    const gain = audio.createGain();
    gain.gain.value = gainPeak;
    src.connect(filter);
    filter.connect(gain);
    gain.connect(master);
    src.start();
  }

  function setMuted(next) {
    muted = Boolean(next);
    if (master && ctx) master.gain.setTargetAtTime(masterLevel(), ctx.currentTime, 0.02);
  }

  function setVolume(next) {
    volume = Math.max(0, Math.min(100, Number(next) || 0));
    if (master && ctx) master.gain.setTargetAtTime(masterLevel(), ctx.currentTime, 0.02);
  }

  globalThis.addEventListener?.("message", (event) => {
    if (event?.data?.type === "STUDIO_MUTE") setMuted(Boolean(event.data.muted));
    else if (event?.data?.type === "STUDIO_VOLUME") setVolume(event.data.volume);
  });

  return {
    unlock: ensure,
    setMuted,
    setVolume,
    getVolume: () => volume,
    isMuted: () => muted,
    sfx(kind = "pickup") {
      if (kind === "shoot") tone(620, 0.08, "sawtooth", 0.12, 220);
      else if (kind === "jump") tone(240, 0.13, "triangle", 0.16, 480);
      else if (kind === "dash") { tone(420, 0.1, "sine", 0.12, 180); noise(0.09, 0.1, 1400); }
      else if (kind === "hit") noise(0.11, 0.22, 650);
      else if (kind === "explosion") { tone(110, 0.26, "sawtooth", 0.2, 42); noise(0.28, 0.24, 520); }
      else if (kind === "victory") { tone(523.25, 0.14, "triangle", 0.18); setTimeout(() => tone(659.25, 0.18, "triangle", 0.18), 90); }
      else if (kind === "gameover") tone(260, 0.35, "sawtooth", 0.18, 95);
      else tone(580, 0.11, "sine", 0.14, 880);
    },
    startMusic(bassPattern = [0, 0, 3, 4], leadPattern = [2, 4, 5, 4, 3, 2, 1, 0]) {
      if (musicPlaying) return;
      musicPlaying = true;
      const stepMs = (60 / bpm / 2) * 1000;
      musicTimer = setInterval(() => {
        if (!musicPlaying || muted || !ctx || ctx.state !== "running") return;
        const bass = scale[bassPattern[Math.floor(step / 2) % bassPattern.length] % scale.length] * 0.5;
        if (step % 2 === 0) tone(bass, 0.18, "triangle", 0.08);
        const lead = scale[leadPattern[step % leadPattern.length] % scale.length];
        if (step % 3 !== 2) tone(lead, 0.12, "sine", 0.05);
        step += 1;
      }, stepMs);
    },
    stopMusic() {
      musicPlaying = false;
      if (musicTimer) clearInterval(musicTimer);
      musicTimer = 0;
    },
  };
}

function createInput(canvas, onFirstGesture) {
  const held = new Set();
  const pressed = new Set();
  const pointer = { x: 0, y: 0, down: false, justPressed: false };
  let gestured = false;

  const unlock = () => {
    if (!gestured) {
      gestured = true;
      onFirstGesture?.();
    }
  };

  const toCanvasCoords = (clientX, clientY) => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    pointer.x = ((clientX - rect.left) / rect.width) * canvas.width;
    pointer.y = ((clientY - rect.top) / rect.height) * canvas.height;
  };

  globalThis.addEventListener("keydown", (event) => {
    if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space"].includes(event.code)) event.preventDefault();
    unlock();
    if (!held.has(event.code)) pressed.add(event.code);
    held.add(event.code);
  });
  globalThis.addEventListener("keyup", (event) => held.delete(event.code));
  canvas.addEventListener("pointerdown", (event) => {
    unlock();
    toCanvasCoords(event.clientX, event.clientY);
    pointer.down = true;
    pointer.justPressed = true;
    canvas.focus?.();
  });
  globalThis.addEventListener("pointermove", (event) => toCanvasCoords(event.clientX, event.clientY));
  globalThis.addEventListener("pointerup", () => { pointer.down = false; });
  const resetHeld = () => {
    held.clear();
    pressed.clear();
    pointer.down = false;
  };
  globalThis.addEventListener?.("blur", resetHeld);
  globalThis.document?.addEventListener?.("visibilitychange", () => {
    if (globalThis.document.hidden) resetHeld();
  });

  return {
    isDown: (code) => held.has(code),
    consumePress(code) {
      if (!pressed.has(code)) return false;
      pressed.delete(code);
      return true;
    },
    pointer,
    endFrame() {
      pressed.clear();
      pointer.justPressed = false;
    },
  };
}

function createJuice() {
  const particles = [];
  const floaters = [];
  let shakeTime = 0;
  let shakeMag = 0;
  let hitStop = 0;

  return {
    shake(mag = 6, duration = 0.18) {
      shakeMag = Math.max(shakeMag, mag);
      shakeTime = Math.max(shakeTime, duration);
    },
    freeze(duration = 0.04) {
      hitStop = Math.max(hitStop, duration);
    },
    burst(x, y, color = "#ffd166", count = 12, speed = 180) {
      for (let i = 0; i < count; i++) {
        const angle = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.4;
        const v = speed * (0.45 + Math.random() * 0.75);
        particles.push({ x, y, vx: Math.cos(angle) * v, vy: Math.sin(angle) * v, life: 0.35 + Math.random() * 0.25, maxLife: 0.6, size: 2 + Math.random() * 3, color });
      }
    },
    floatText(x, y, text, color = "#ffffff") {
      floaters.push({ x, y, text, color, life: 0.75, maxLife: 0.75 });
    },
    step(dt) {
      if (hitStop > 0) {
        hitStop = Math.max(0, hitStop - dt);
        return false;
      }
      if (shakeTime > 0) shakeTime = Math.max(0, shakeTime - dt);
      else shakeMag = 0;
      for (let i = particles.length - 1; i >= 0; i--) {
        const p = particles[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vx *= 0.94;
        p.vy *= 0.94;
        p.life -= dt;
        if (p.life <= 0) particles.splice(i, 1);
      }
      for (let i = floaters.length - 1; i >= 0; i--) {
        const f = floaters[i];
        f.y -= 36 * dt;
        f.life -= dt;
        if (f.life <= 0) floaters.splice(i, 1);
      }
      return true;
    },
    cameraOffset() {
      if (shakeTime <= 0) return { x: 0, y: 0 };
      return { x: (Math.random() - 0.5) * 2 * shakeMag, y: (Math.random() - 0.5) * 2 * shakeMag };
    },
    draw(ctx) {
      for (const p of particles) {
        ctx.globalAlpha = Math.max(0, p.life / p.maxLife);
        ctx.fillStyle = p.color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      ctx.font = "700 15px system-ui, sans-serif";
      ctx.textAlign = "center";
      for (const f of floaters) {
        ctx.globalAlpha = Math.max(0, f.life / f.maxLife);
        ctx.fillStyle = f.color;
        ctx.fillText(f.text, f.x, f.y);
      }
      ctx.globalAlpha = 1;
    },
  };
}

function registerQAHook(getter) {
  global.__GAME_QA__ = { snapshot: getter };
}

global.ArcadeKit = { safeStorage, createLoop, createAudioEngine, createInput, createJuice, registerQAHook };
})(globalThis);
