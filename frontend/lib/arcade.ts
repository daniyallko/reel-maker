export type ArcadeKind = "platformer" | "run-and-gun";
export type ArcadeTheme = "forest" | "cavern" | "sky";
export type Difficulty = "easy" | "normal" | "hard";
export type TerrainRoute = "classic" | "ridge" | "viaduct";
export type Ledge = { x: number; y: number; width: number };
export type ArcadeLevel = {
  version: 1; kind: ArcadeKind; title: string; objective: string; theme: ArcadeTheme; difficulty: Difficulty;
  platforms: Ledge[]; enemies: number[]; checkpoint: number; exit: number; pickups: string[];
  route?: TerrainRoute;
};

export const ARCADE_KEY = "link2reel:arcade:v1";
export const CHECKPOINTS = [420, 998, 1730, 2390] as const;
export const GROUND = [
  { x: 0, y: 440, width: 614 }, { x: 700, y: 440, width: 618 },
  { x: 1416, y: 440, width: 632 }, { x: 2139, y: 440, width: 744 },
];
export const MIN_EXIT = 2560;
export const MAX_EXIT = 2800;
export const WIDTH = 960;
export const HEIGHT = 540;
export const WORLD_WIDTH = 2883;
const TERRAIN = {
  classic: GROUND,
  ridge: [[0, 560], [674, 1204], [1305, 1990], [2101, WORLD_WIDTH]].map(([x, end]) => ({ x, y: 440, width: end - x })),
  viaduct: [[0, 675], [765, 1337], [1468, 1978], [2089, WORLD_WIDTH]].map(([x, end]) => ({ x, y: 440, width: end - x })),
};

export const TERRAIN_NAMES: Record<TerrainRoute, string> = { classic: "Trail", ridge: "Ridge", viaduct: "Viaduct" };
export const groundFor = (level: Pick<ArcadeLevel, "route">) => TERRAIN[level.route ?? "classic"];
export const patrolPosition = (x: number, level: Pick<ArcadeLevel, "route">) =>
  groundFor(level).some((g) => x >= g.x + 25 && x <= g.x + g.width - 25);

export function collectibleSpots(level: ArcadeLevel) {
  const ground = groundFor(level);
  return level.pickups.map((text, i) => {
    const platform = level.platforms[Math.floor((i + 1) * level.platforms.length / (level.pickups.length + 1))];
    if (platform) return { x: platform.x + platform.width / 2, y: platform.y - 26, text, surface: platform };
    const requested = 290 + i * 360;
    const surface = ground.find((ledge) => requested <= ledge.x + ledge.width) ?? ground[ground.length - 1];
    return { x: Math.max(surface.x + 24, Math.min(surface.x + surface.width - 24, requested)), y: 388, text, surface };
  });
}

export function unreachableTargets(level: ArcadeLevel) {
  const ground = groundFor(level);
  const surfaces = [...ground, ...level.platforms];
  const reachable = new Set<Ledge>([ground[0]]);
  for (const from of reachable) {
    for (const to of surfaces) {
      const rise = from.y - to.y;
      const maxGap = Math.floor(300 * (735 + Math.sqrt(735 ** 2 - 2 * 1460 * Math.min(rise, 165))) / 1460) - 24;
      const gap = Math.max(0, from.x - to.x - to.width, to.x - from.x - from.width);
      if (rise <= 165 && gap <= maxGap) reachable.add(to);
    }
  }
  const targetReachable = (x: number) => ground.some((ledge) => x >= ledge.x && x <= ledge.x + ledge.width && reachable.has(ledge));
  return [
    ...(!targetReachable(level.checkpoint) ? ["Checkpoint"] : []),
    ...(!targetReachable(level.exit) ? ["Exit"] : []),
    ...collectibleSpots(level).filter((spot) => !reachable.has(spot.surface)).map((spot) => spot.text),
  ];
}

export function arcadeSeed(text: string) {
  let seed = 0;
  for (const letter of text) seed = Math.imul(seed, 31) + letter.charCodeAt(0) | 0;
  return seed >>> 0;
}

export function planArcade(kind: ArcadeKind, difficulty: Difficulty, world: ArcadeTheme | "auto", brief: string) {
  const lines = brief.trim().split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const directive = /^(?:title|goal|objective|patrols|enemies)\s*:/i;
  const [first, ...notes] = lines.filter((line) => !directive.test(line) && !/^collectible\s*:/i.test(line));
  const requestedTitle = lines.find((line) => /^title\s*:\s*.+/i.test(line))?.replace(/^title\s*:\s*/i, "");
  const heading = requestedTitle || first?.replace(/^#+\s*/, "")
    .replace(/^(?:please\s+)?(?:build|make|create|design)\s+(?:(?:me\s+)?(?:a|an)\s+)?(?:2d\s+)?(?:platformer|run.and.gun|arcade|game)(?:\s+game)?\s+(?:about|where|set in)\s+(?:(?:a|an)\s+)?/i, "");
  const titleText = heading?.trim().slice(0, 64);
  const title = titleText ? titleText.charAt(0).toUpperCase() + titleText.slice(1) : kind === "platformer" ? "Lantern Trail" : "Relay Outpost";
  const theme = world !== "auto" ? world : /cave|cavern|mine|volcan|underground/i.test(brief) ? "cavern" :
    /sky|cloud|space|star|orbit|relay/i.test(brief) || (!brief && kind === "run-and-gun") ? "sky" : "forest";
  const seed = arcadeSeed(lines.join("\n") || title);
  const route = brief.trim() ? (["classic", "ridge", "viaduct"] as const)[seed % 3] : undefined;
  const directiveCount = brief.match(/^(?:patrols|enemies)\s*:\s*(\d{1,2})\s*$/im)?.[1];
  const patrolCount = directiveCount === undefined ? (/\b(?:no|without) (?:enemy patrols|patrols|enemies)\b/i.test(brief) ? 0 : undefined) : Number(directiveCount);
  const requestedGoal = brief.match(/^(?:goal|objective)\s*:\s*(\S[^\r\n]*)/im)?.[1].trim();
  const destination = brief.match(/\b(?:reach|head to|finish at|get to)\s+([^.!?;\r\n]+)/i)?.[1] ??
    brief.match(/\bdeliver(?:ing)?\s+[^.!?;\r\n]+?\s+to\s+([^.!?;\r\n]+)/i)?.[1];
  const objective = (requestedGoal || (destination && "Reach " + destination.trim() + "."))?.slice(0, 180);
  const pickupLines = lines.filter((line) => /^collectible\s*:/i.test(line));
  const pickups = [...new Set((pickupLines.length ? pickupLines : notes).map((line) =>
    line.replace(/^(?:collectible\s*:\s*)|^[-*#\d.\s]+/i, "").slice(0, 80)).filter(Boolean))].slice(0, 6);
  return { kind, difficulty, title, theme, seed, route, patrolCount,
    objective: objective || (kind === "platformer" ? "Recover the beacons and reach the exit." : "Cross the outpost and reach the exit. Your blaster can clear the patrols."),
    pickups: pickups.length ? pickups : ["Signal beacon", "Trail marker", "Power cell", "Relay key"] };
}

export function assembleArcade({ kind, difficulty, title, theme, seed, route, patrolCount, objective, pickups }: ReturnType<typeof planArcade>): ArcadeLevel {
  const formations = [[320, 302], [322, 284], [296, 314]];
  const platforms = groundFor({ route }).flatMap((section, i) => {
    const heights = formations[(seed + i) % formations.length];
    return heights.map((y, j) => ({ x: section.x + 175 + j * 246 + ((seed >>> (i * 3)) & 31), y, width: 116 + 12 * j }));
  });
  const basePatrols = difficulty === "easy" ? [480, 1140, 1870, 2530] :
    difficulty === "hard" ? [310, 500, 890, 1150, 1580, 1875, 2300, 2525, 2650] : [460, 920, 1175, 1690, 1920, 2480, 2620];
  const patrolPositions = [360, 480, 545, 802, 932, 1125, 1240, 1510, 1660, 1900, 1970, 2280, 2500, 2630];
  const safePatrols = patrolPositions.filter((x) => patrolPosition(x, { route }));
  const enemies = patrolCount === undefined ? basePatrols.filter((x) => patrolPosition(x, { route })) : safePatrols.slice(0, patrolCount);
  return { version: 1, kind, title, theme, difficulty, platforms, enemies, checkpoint: 1730, exit: 2740, ...(route ? { route } : {}), objective, pickups };
}

export function createArcade(kind: ArcadeKind, difficulty: Difficulty = "normal", world: ArcadeTheme | "auto" = "auto", brief = ""): ArcadeLevel {
  return assembleArcade(planArcade(kind, difficulty, world, brief));
}

export function validLevel(value: unknown): value is ArcadeLevel {
  if (!value || typeof value !== "object") return false;
  const item = value as ArcadeLevel;
  const integer = (n: number, low: number, high: number) => Number.isInteger(n) && n >= low && n <= high;
  const shortText = (s: unknown, limit: number) => typeof s === "string" && !!s.trim() && s.length <= limit;
  return item.version === 1 && ["platformer", "run-and-gun"].includes(item.kind) &&
    ["forest", "cavern", "sky"].includes(item.theme) && ["easy", "normal", "hard"].includes(item.difficulty) &&
    (item.route === undefined || Object.hasOwn(TERRAIN, item.route)) &&
    shortText(item.title, 64) && shortText(item.objective, 180) && CHECKPOINTS.some((x) => item.checkpoint === x) &&
    integer(item.exit, MIN_EXIT, MAX_EXIT) && Array.isArray(item.platforms) && item.platforms.length <= 12 &&
    item.platforms.every((p) => p && integer(p.x, 136, 2640) && integer(p.y, 252, 363) && integer(p.width, 60, 200)) &&
    Array.isArray(item.enemies) && item.enemies.length <= 14 && new Set(item.enemies).size === item.enemies.length &&
    item.enemies.every((x) => integer(x, 220, 2670) && patrolPosition(x, item)) &&
    Array.isArray(item.pickups) && item.pickups.length >= 1 && item.pickups.length <= 6 && item.pickups.every((text) => shortText(text, 80));
}

export function saveArcade(level: ArcadeLevel, brief: string) {
  localStorage.setItem(ARCADE_KEY, JSON.stringify({ level, brief }));
}

export function loadArcade(): { level: ArcadeLevel; brief: string } | null {
  try {
    const saved = JSON.parse(localStorage.getItem(ARCADE_KEY) || "null");
    return validLevel(saved?.level) ? { level: saved.level, brief: typeof saved.brief === "string" ? saved.brief : "" } : null;
  } catch { return null; }
}
