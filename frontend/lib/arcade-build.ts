import { assembleArcade, planArcade, TERRAIN_NAMES, unreachableTargets, validLevel, type ArcadeKind, type ArcadeLevel, type ArcadeTheme, type Difficulty } from "./arcade";
import { gameRequest } from "./mini-game";

const PREFIX = "link2reel:arcade:build:v1:";
const ID = /^[a-f0-9]{32}$/;
const SOURCE_LIMIT = 30000;

export type BuildEntry = { stage: string; text: string; at: number; error?: boolean; kind?: string };
export type ArcadeBuild = {
  id: string;
  level: ArcadeLevel;
  brief: string;
  entries: BuildEntry[];
  preview: "opening" | "ready" | "failed";
};

export function arcadeBuildPath(id: string, draftId?: string) {
  const query = new URLSearchParams({ build: id });
  if (draftId) query.set("draft", draftId);
  return `/arcade/?${query}`;
}

export function saveArcadeBuild(build: ArcadeBuild) {
  sessionStorage.setItem(`${PREFIX}${build.id}`, JSON.stringify(build));
}

export function loadArcadeBuild(id: string): ArcadeBuild | null {
  if (!ID.test(id)) return null;
  try {
    const build = JSON.parse(sessionStorage.getItem(`${PREFIX}${id}`) || "null");
    if (build?.id !== id || !validLevel(build.level) || typeof build.brief !== "string" || !Array.isArray(build.entries) ||
        !["opening", "ready", "failed"].includes(build.preview)) return null;
    return build;
  } catch { return null; }
}

export async function readGameSources(description: string, files: File[], report: (text: string) => void) {
  const notes = [description.trim()].filter(Boolean);
  let total = notes[0]?.length ?? 0;
  if (total > SOURCE_LIMIT) throw Error("Keep your description and source text within 30,000 characters.");

  if (files.length) {
    for (const file of files) {
      report(`Reading ${file.name}.`);
      let note: string;
      if (/\.(txt|md)$/i.test(file.name)) {
        try { note = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()); }
        catch { throw Error(`${file.name} could not be read as UTF-8 text.`); }
      } else {
        const body = new FormData();
        body.append("file", file);
        ({ text: note } = await gameRequest<{ text: string }>("document", body));
      }
      note = note.trim();
      if (!note) throw Error(`${file.name} contains no readable text.`);
      total += note.length + (notes.length ? 1 : 0);
      if (total > SOURCE_LIMIT) throw Error("Keep your description and source text within 30,000 characters.");
      notes.push(note);
      report(`Read ${note.length.toLocaleString()} characters from ${file.name}.`);
    }
  }
  return notes.join("\n");
}

export async function buildArcade(input: { kind: ArcadeKind; difficulty: Difficulty; world: ArcadeTheme | "auto"; description: string; files: File[] },
  onEntry: (entry: BuildEntry) => void) {
  const entries: BuildEntry[] = [];
  let stage = "Input";
  function report(text: string, error?: boolean) {
    const entry = { stage, text, at: Date.now(), ...(error ? { error } : {}) };
    entries.push(entry);
    onEntry(entry);
  }
  async function begin(name: string, text: string) {
    stage = name;
    report(text);
    await new Promise<void>((resolve) => setTimeout(resolve, 0));
  }

  try {
    await begin("Input", `${input.kind === "platformer" ? "Platformer" : "Run and Gun"} build started · ${input.difficulty} difficulty.`);
    await begin("Sources", input.files.length ? "Reading attached documents." : "Reading the brief.");
    const brief = await readGameSources(input.description, input.files, report);
    await begin("Plan", "Interpreting the brief with the local game templates.");
    const plan = planArcade(input.kind, input.difficulty, input.world, brief);
    report(`${plan.title} · ${plan.theme} world · ${TERRAIN_NAMES[plan.route ?? "classic"]} route.`);

    await begin("Build level", "Placing platforms, patrols, collectibles, a checkpoint, and an exit.");
    const level = assembleArcade(plan);
    report(`${level.platforms.length} platforms · ${level.enemies.length} patrols · ${level.pickups.length} collectibles.`);

    await begin("Validate", "Checking game data and routes to the checkpoint, exit, and collectibles.");
    if (!validLevel(level)) throw Error("The generated level is outside the supported layout bounds.");
    const unreachable = unreachableTargets(level);
    if (unreachable.length) throw Error(`No supported route to: ${unreachable.join(", ")}.`);
    report("Level data and reachability checks passed.");

    await begin("Preview", "Saving this new game preview for the arcade editor.");
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (value) => value.toString(16).padStart(2, "0")).join("");
    const build: ArcadeBuild = { id, level, brief, entries, preview: "opening" };
    stage = "Save preview";
    try { saveArcadeBuild(build); }
    catch { throw Error("Browser storage could not save this game preview. Free some site storage or allow it, then try again."); }
    return build;
  } catch (cause) {
    report(cause instanceof Error ? cause.message : "The game build failed.", true);
    throw cause;
  }
}
