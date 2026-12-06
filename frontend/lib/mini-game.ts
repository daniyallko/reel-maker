export type GameKind = "sort" | "order" | "explore";
export type GameItem = { label: string; detail: string; group: 0 | 1 };
export type Game = {
  version: 1;
  kind: GameKind;
  title: string;
  instructions: string;
  groups: [string, string];
  items: GameItem[];
  theme: "orchid" | "forest" | "ocean";
  font: "modern" | "serif" | "mono";
  sound: boolean;
  points: number;
};

export const GAME_FORMATS = {
  sort: { name: "Sort & Match", hint: "Sort cards into two groups." },
  order: { name: "Put It in Order", hint: "Build a sequence one step at a time." },
  explore: { name: "Explore & Reveal", hint: "Open hotspots and uncover details." },
};

const EXAMPLES: Record<GameKind, { title: string; groups?: [string, string]; entries: [string, string][] }> = {
  order: { title: "The water cycle", groups: ["Water changes form", "Water moves or gathers"], entries: [
    ["Evaporation", "Water warms and becomes vapor."],
    ["Condensation", "Cooling vapor forms tiny drops that gather into clouds."],
    ["Precipitation", "Water falls from clouds as rain, snow, sleet, or hail."],
    ["Collection", "Water gathers in rivers, lakes, oceans, and the ground."],
  ] },
  sort: { title: "Our solar system", groups: ["Rocky planets", "Giant planets"], entries: [
    ["Mercury", "Mercury has a rocky surface."], ["Mars", "Mars is a rocky planet with a thin atmosphere."],
    ["Jupiter", "Jupiter is a gas giant."], ["Neptune", "Neptune is an ice giant."],
  ] },
  explore: { title: "Inside a volcano", entries: [
    ["Magma chamber", "A region beneath the surface where magma can collect."],
    ["Vent", "An opening through which volcanic material reaches the surface."],
    ["Crater", "A depression around the opening of a volcano."],
    ["Lava flow", "Molten rock that moves across the surface after an eruption."],
  ] },
};

export function exampleGame(kind: GameKind): Game {
  const example = EXAMPLES[kind];
  return {
    version: 1, title: example.title, kind, instructions: GAME_FORMATS[kind].hint,
    groups: example.groups ?? ["Group A", "Group B"],
    items: example.entries.map(([label, detail], i) => ({ label, detail, group: i < 2 ? 0 : 1 })),
    theme: "orchid", font: "modern", sound: false, points: 10,
  };
}

const PLACEHOLDER = "Add a source detail here.";
const titleCase = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function gameFromSource(source: string, kind: GameKind, settings: Game): { game: Game; needsReview: boolean } {
  const clean = source.trim();
  const topic = clean.toLowerCase().replace(/[.?!]$/, "");
  const curated = (Object.keys(EXAMPLES) as GameKind[]).find((entry) =>
    EXAMPLES[entry].title.toLowerCase() === topic || EXAMPLES[entry].title.toLowerCase().replace(/^the /, "") === topic);
  const appearance = { theme: settings.theme, font: settings.font, sound: settings.sound, points: settings.points };
  if (curated && (kind === "explore" || curated === kind || (curated === "order" && kind === "sort"))) {
    return { game: { ...exampleGame(curated), ...appearance, kind, instructions: GAME_FORMATS[kind].hint }, needsReview: false };
  }

  const lines = clean.split(/\r?\n/).map((line) => line.replace(/^\s*[-*#\s]+/, "").trim()).filter(Boolean);
  const titleLine = lines[0] ?? "Untitled game";
  const hasHeading = lines.length > 1 && titleLine.length < 65 && !/[|.!?]$/.test(titleLine) && !titleLine.includes("|");
  const material = hasHeading ? lines.slice(1) : lines;
  const entries = material.flatMap((line) => line.includes("|") ? [line] : line.match(/[^.!?]+(?:[.!?]+|$)/g) ?? [line]);
  const groups = [...new Set(entries.filter((line) => line.includes("|")).map((line) => line.split("|")[1].trim()).filter(Boolean))];
  const explicitSort = kind === "sort" && groups.length === 2 && entries.length >= 3 && entries.every((line) => line.includes("|"));
  const seen = new Set<string>();
  const parsed: GameItem[] = [];
  for (const entry of entries) {
    const [rawLabel, ...details] = entry.split("|");
    const label = titleCase(rawLabel.trim().replace(/^\d+[.)]\s*/, "").split(/\s+/).slice(0, 9).join(" ")).slice(0, 64);
    if (!label || seen.has(label.toLowerCase())) continue;
    seen.add(label.toLowerCase());
    const category = details[0]?.trim();
    const detail = explicitSort ? details.slice(1).join("|").trim() || category : details.join("|").trim();
    parsed.push({ label, detail: (detail || (kind === "sort" ? PLACEHOLDER : entry.trim())).slice(0, 240),
      group: explicitSort && category === groups[1] ? 1 : 0 });
  }
  const items = parsed.slice(0, 8);
  if (explicitSort && items.length === 8 && new Set(items.map((item) => item.group)).size === 1) {
    const other = parsed.find((item) => item.group !== items[0].group);
    if (other) items[7] = other;
  }
  let number = 1;
  while (items.length < 3) {
    const label = `Add item ${number++}`;
    if (!seen.has(label.toLowerCase())) items.push({ label, detail: PLACEHOLDER, group: 1 });
  }
  if (kind === "sort" && !explicitSort && items.every((item) => item.group === 0)) {
    // Keep the draft playable while making the suggested group assignment visible in the editor.
    items[items.length - 1].group = 1;
  }
  return {
    game: { ...exampleGame(kind), ...appearance, title: titleCase(hasHeading || !titleLine.includes("|") ? titleLine.slice(0, 64) : "Your mini-game"),
      groups: explicitSort ? [groups[0].slice(0, 64), groups[1].slice(0, 64)] : ["Group A", "Group B"], items },
    needsReview: items.some((item) => item.detail === PLACEHOLDER) || (kind === "sort" && !explicitSort),
  };
}

export function gameProblem(game: Game): string {
  if (!game.title.trim() || !game.instructions.trim() || game.items.some((item) => !item.label.trim() || !item.detail.trim())) {
    return "Add a title, instructions, and text for every item.";
  }
  if (new Set(game.items.map((item) => item.label.trim().toLowerCase())).size !== game.items.length) {
    return "Give each item a distinct label.";
  }
  if (game.kind === "sort" && (!game.groups.every((group) => group.trim()) ||
      game.groups[0].trim().toLowerCase() === game.groups[1].trim().toLowerCase() || new Set(game.items.map((item) => item.group)).size !== 2)) {
    return "Give the two groups distinct names and place at least one item in each.";
  }
  return "";
}

export class GameRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function gameRequest<T>(path: string, body?: FormData | object, method = body ? "POST" : "GET"): Promise<T> {
  const isForm = body instanceof FormData;
  const response = await fetch(`/api/games/${path}`, body ? {
    method, body: isForm ? body : JSON.stringify(body),
    headers: isForm ? undefined : { "Content-Type": "application/json" },
  } : { method, cache: "no-store" });
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new GameRequestError(typeof detail === "string" ? detail : "The game service couldn’t finish that request.", response.status);
  }
  return response.status === 204 ? undefined as T : response.json();
}
