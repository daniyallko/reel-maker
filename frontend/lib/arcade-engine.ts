import { arcadeSeed, collectibleSpots, groundFor, HEIGHT, WIDTH, WORLD_WIDTH, type ArcadeLevel } from "./arcade";

export type Action = "left" | "right" | "jump" | "fire";
export const STEP = 1 / 120;
const SPEED = 300;
const BODY = { width: 29, height: 38 };
const START = 76;

type Patrol = { x: number; center: number; y: number; alive: boolean; direction: number };
type Beacon = { x: number; y: number; text: string; collected: boolean };
type Bolt = { x: number; y: number; vx: number; life: number };

export function startLevel(level: ArcadeLevel) {
  return {
    x: START, y: 440 - BODY.height, vx: 0, vy: 0, facing: 1, grounded: true, coyote: 0,
    jumpHeld: false, airJump: true,
    checkpoint: false, completed: false, health: 3, invulnerable: 0, fireDelay: 0, time: 0, score: 0, clue: "", falls: 0,
    bolts: [] as Bolt[],
    patrols: level.enemies.map((x, index): Patrol => ({ x, center: x, y: 408, alive: true, direction: index % 2 ? 1 : -1 })),
    surfaces: [...groundFor(level), ...level.platforms],
    scenery: arcadeSeed(level.title + "\n" + level.objective),
    beacons: collectibleSpots(level).map(({ x, y, text }): Beacon => ({ x, y, text, collected: false })),
  };
}

export type Run = ReturnType<typeof startLevel>;

function intersects(ax: number, ay: number, aw: number, ah: number, bx: number, by: number, bw: number, bh: number) {
  return ax < bx + bw && ax + aw > bx && ay < by + bh && ay + ah > by;
}

export function advance(run: Run, level: ArcadeLevel, input: ReadonlySet<Action>, dt = STEP) {
  if (run.completed) return;
  const right = Number(input.has("right")) - Number(input.has("left"));
  run.time += dt;
  run.fireDelay = Math.max(0, run.fireDelay - dt);
  run.invulnerable = Math.max(0, run.invulnerable - dt);
  run.coyote = run.grounded ? .085 : Math.max(0, run.coyote - dt);
  run.vx = right * SPEED;
  if (right) run.facing = right;
  const jump = input.has("jump");
  if (jump && run.coyote > 0) {
    run.vy = -735;
    run.coyote = 0;
    run.grounded = false;
  } else if (jump && !run.jumpHeld && run.airJump && run.y < 478) {
    run.airJump = false;
    run.vy = -610;
  }
  run.jumpHeld = jump;
  if (level.kind === "run-and-gun" && input.has("fire") && run.fireDelay <= 0) {
    run.bolts.push({ x: run.x + BODY.width / 2, y: run.y + 18, vx: 640 * run.facing, life: .95 });
    run.fireDelay = .23;
  }
  run.x = Math.min(WORLD_WIDTH - BODY.width, Math.max(0, run.x + run.vx * dt));
  const lastBottom = run.y + BODY.height;
  run.vy = Math.min(900, run.vy + 1460 * dt);
  run.y += run.vy * dt;
  run.grounded = false;
  if (run.vy >= 0) {
    let landing = Infinity;
    for (const surface of run.surfaces) {
      if (run.x + BODY.width > surface.x && run.x < surface.x + surface.width &&
          lastBottom <= surface.y + 1 && run.y + BODY.height >= surface.y) landing = Math.min(landing, surface.y);
    }
    if (landing !== Infinity) {
      run.y = landing - BODY.height;
      run.vy = 0;
      run.grounded = true;
      run.airJump = true;
    }
  }

  const speed = level.difficulty === "hard" ? 104 : level.difficulty === "easy" ? 35 : 67;
  for (const bot of run.patrols) {
    if (!bot.alive) continue;
    const ground = groundFor(level).find((piece) => bot.center >= piece.x && bot.center < piece.x + piece.width);
    if (!ground) continue;
    const limitLeft = Math.max(ground.x, bot.center - 44);
    const limitRight = Math.min(ground.x + ground.width - 30, bot.center + 44);
    bot.x += bot.direction * dt * speed;
    if (bot.x <= limitLeft || bot.x >= limitRight) {
      bot.x = Math.min(limitRight, Math.max(limitLeft, bot.x));
      bot.direction *= -1;
    }
    if (intersects(run.x, run.y, BODY.width, BODY.height, bot.x, bot.y, 30, 32)) {
      if (run.vy > 0 && lastBottom <= bot.y + 12) {
        bot.alive = false;
        run.vy = -405;
        run.score += 25;
      } else if (run.invulnerable <= 0) {
        run.health--;
        run.invulnerable = 1.45;
      }
    }
  }
  for (const bolt of run.bolts) {
    bolt.x += bolt.vx * dt;
    bolt.life -= dt;
    const hit = run.patrols.find((bot) => bot.alive && intersects(bolt.x - 5, bolt.y - 4, 10, 8, bot.x, bot.y, 30, 32));
    if (hit && bolt.life > 0) {
      hit.alive = false;
      bolt.life = 0;
      run.score += 25;
    }
  }
  run.bolts = run.bolts.filter((bolt) => bolt.life > 0);
  for (const beacon of run.beacons) {
    if (!beacon.collected && intersects(run.x, run.y, BODY.width, BODY.height, beacon.x - 13, beacon.y - 12, 26, 24)) {
      beacon.collected = true;
      run.score += 10;
      run.clue = beacon.text;
    }
  }
  if (!run.checkpoint && run.x + BODY.width >= level.checkpoint && run.x < level.checkpoint + 60 && run.y > 245 && run.y < 445) {
    run.checkpoint = true;
    run.clue = "Checkpoint saved";
  }
  if (run.x + BODY.width >= level.exit && run.y > 245 && run.y < 447) run.completed = true;
  if (run.y > HEIGHT + 54 || run.health <= 0) {
    run.falls++;
    run.x = run.checkpoint ? level.checkpoint + 38 : START;
    run.y = 440 - BODY.height;
    run.health = 3;
    run.vy = 0;
    run.grounded = true;
    run.airJump = true;
    run.invulnerable = 1.6;
    run.bolts = [];
    run.clue = run.checkpoint ? "Returned to the checkpoint" : "Returned to the start";
  }
}

const PALETTES = {
  forest: { sky: "#111c2b", hills: "#153231", light: "#7ed9b4", ground: "#293a36", bright: "#a5f4c7" },
  cavern: { sky: "#1b1528", hills: "#30233b", light: "#ffb178", ground: "#413249", bright: "#f3c1fc" },
  sky: { sky: "#14203e", hills: "#293750", light: "#93dbff", ground: "#2e3e59", bright: "#c4e7ff" },
};

const HORIZON_TINTS = {
  forest: ["#254b48", "#554344", "#24445a", "#3a5140"],
  cavern: ["#472a46", "#5a382c", "#263c53", "#48365a"],
  sky: ["#375275", "#674961", "#2d6068", "#55557e"],
};

export function drawArcade(ctx: CanvasRenderingContext2D, level: ArcadeLevel, run: Run) {
  const palette = PALETTES[level.theme];
  const camera = Math.round(Math.max(0, Math.min(WORLD_WIDTH - WIDTH, run.x - WIDTH * .32)));
  const box = (x: number, y: number, width: number, height: number, color: string) => {
    ctx.fillStyle = color;
    ctx.fillRect(Math.round(x), Math.round(y), width, height);
  };
  const glow = ctx.createLinearGradient(0, 0, 0, HEIGHT);
  glow.addColorStop(0, palette.sky);
  glow.addColorStop(1, HORIZON_TINTS[level.theme][run.scenery % 4]);
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, WIDTH, HEIGHT);
  for (let i = 0; i < 72; i++) {
    const x = ((i * 113 - camera * .14) % 1000 + 1000) % 1000;
    box(x, 25 + (i * 79) % 264, i % 7 ? 2 : 3, 2, i % 5 === 0 ? palette.bright : "#ffffff35");
  }
  if (level.theme !== "cavern") {
    const x = 161 + ((run.scenery >>> 8) % 630) - camera * .09;
    const y = 95 + ((run.scenery >>> 18) % 100);
    const radius = 25 + ((run.scenery >>> 25) % 33);
    const halo = ctx.createRadialGradient(x, y, radius / 2, x, y, radius * 2);
    halo.addColorStop(0, palette.light + "55");
    halo.addColorStop(1, palette.light + "00");
    ctx.fillStyle = halo;
    ctx.fillRect(x - radius * 2, y - radius * 2, radius * 4, radius * 4);
    ctx.fillStyle = palette.light + "aa";
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fill();
  }

  for (let i = -1; i < 10; i++) {
    const x = i * 137 - (camera * .24 % 137);
    const y = 247 + ((i * i * 41 + (run.scenery >>> 12)) % 119);
    ctx.fillStyle = palette.hills;
    ctx.beginPath();
    ctx.moveTo(x - 82, 451); ctx.lineTo(x + 20, y); ctx.lineTo(x + 46, y + 13); ctx.lineTo(x + 143, 451); ctx.fill();
  }
  ctx.fillStyle = palette.hills;
  for (let i = -1; i <= 11; i++) {
    const variation = (run.scenery >>> ((i + 1) * 3 % 26)) & 63;
    const x = i * 99 + variation - (camera * .45 % 99);
    const height = 40 + variation;
    ctx.beginPath();
    if (level.theme === "cavern") {
      ctx.moveTo(x - 49, 0); ctx.lineTo(x + 44, 0); ctx.lineTo(x + 6, height + 28);
    } else if (level.theme === "forest") {
      ctx.moveTo(x - 23, 440); ctx.lineTo(x, 440 - height); ctx.lineTo(x + 23, 440);
    } else {
      ctx.moveTo(x - 32, 329); ctx.lineTo(x + 55, 329); ctx.lineTo(x + 16, 354 + variation / 3);
    }
    ctx.fill();
  }
  ctx.save();
  ctx.translate(-camera, 0);
  for (const { x, y, width } of run.surfaces) {
    if (x + width < camera || x > camera + WIDTH) continue;
    box(x, y, width, y === 440 ? 100 : 14, palette.ground);
    box(x, y, width, 4, palette.light);
    for (let dx = 7; dx + 8 < width; dx += 22) box(x + dx, y + 7, 7, 3, "#ffffff21");
  }
  box(level.checkpoint, 345, 4, 95, palette.bright);
  box(level.checkpoint + 4, 351, 33, 20, run.checkpoint ? "#72ffbc" : "#f7ba72");
  box(level.exit, 340, 69, 100, palette.light);
  box(level.exit + 7, 347, 55, 93, palette.sky);
  box(level.exit + 13, 362, 43, 58, "#ffffff20");
  for (let dash = 0; dash < 4; dash++) box(level.exit + 14 + dash * 10, 364 + dash * 8, 12, 4, palette.bright);
  for (const beacon of run.beacons) if (!beacon.collected) {
    const top = beacon.y + Math.sin(run.time * 4 + beacon.x) * 4;
    box(beacon.x - 8, top - 8, 16, 16, "#e9a953"); box(beacon.x - 4, top - 5, 8, 10, "#fff1af");
  }
  for (const bot of run.patrols) if (bot.alive) {
    box(bot.x + 3, bot.y + 6, 24, 21, "#e37c85"); box(bot.x + 1, bot.y + 25, 28, 5, "#a8445d");
    box(bot.x + (bot.direction > 0 ? 16 : 5), bot.y + 10, 9, 5, "#ffe1ad");
  }
  for (const bolt of run.bolts) {
    box(bolt.x - 8, bolt.y - 2, 16, 4, "#93f7ff"); box(bolt.x - 2, bolt.y - 4, 7, 8, "#f1ffff");
  }
  if (run.invulnerable === 0 || Math.floor(run.invulnerable * 16) % 2 === 0) {
    const stride = run.grounded && run.vx ? Math.sin(run.time * 23) * 4 : 0;
    box(run.x + 4, run.y, 22, 19, "#f8c968"); box(run.x + (run.facing > 0 ? 13 : 5), run.y + 7, 12, 6, "#2e3245");
    box(run.x + 6, run.y + 18, 18, 15, palette.bright);
    box(run.x + 6 + stride, run.y + 31, 7, 7, "#f9f4eb"); box(run.x + 17 - stride, run.y + 31, 7, 7, "#f9f4eb");
    if (level.kind === "run-and-gun") box(run.x + (run.facing > 0 ? 20 : -9), run.y + 17, 18, 5, "#93f7ff");
  }
  ctx.restore();
}
