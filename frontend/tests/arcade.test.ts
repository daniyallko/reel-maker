import { describe, expect, it } from "vitest";
import { createArcade, groundFor, unreachableTargets, validLevel } from "@/lib/arcade";
import { advance, startLevel, type Action } from "@/lib/arcade-engine";

describe("2D level engine", () => {
  for (const mode of ["platformer", "run-and-gun"] as const) {
    it(`creates and clears a ${mode} from a brief`, () => {
      const level = createArcade(mode, "normal", "auto", "Cavern relay\nFollow the old signal.");
      expect(validLevel(level)).toBe(true);
      expect(level.theme).toBe("cavern");
      expect(level.pickups).toEqual(["Follow the old signal."]);
      const run = startLevel(level);
      for (let step = 0; !run.completed && step < 3600; step++) {
        const controller = new Set<Action>(["right"]);
        const approachingGap = groundFor(level).slice(0, -1).some((surface) => {
          const edge = surface.x + surface.width;
          return run.x >= edge - 88 && run.x < edge + 12;
        });
        if (approachingGap) controller.add("jump");
        if (mode === "run-and-gun") controller.add("fire");
        advance(run, level, controller);
      }
      expect(run.completed).toBe(true);
      expect(run.checkpoint).toBe(true);
      if (mode === "run-and-gun") expect(run.patrols.some((bot) => !bot.alive)).toBe(true);
    });
  }

  it("returns to a saved checkpoint after falling", () => {
    const level = { ...createArcade("platformer"), checkpoint: 420, platforms: [], enemies: [] };
    const run = startLevel(level);
    for (let i = 0; i < 1000 && run.falls === 0; i++) advance(run, level, new Set(["right"]));
    expect(run.checkpoint).toBe(true);
    expect(run.falls).toBe(1);
    expect(run.x).toBe(458);
  });

  it("lets the player jump once more in midair", () => {
    const level = createArcade("platformer");
    const run = startLevel(level);
    advance(run, level, new Set(["jump"]));
    for (let i = 0; i < 56; i++) advance(run, level, new Set());
    expect(run.grounded).toBe(false);
    advance(run, level, new Set(["jump"]));
    expect(run.vy).toBeLessThan(-550);
    expect(run.airJump).toBe(false);
  });

  it("validates game edits against the terrain and keeps every exit on solid ground", () => {
    const level = createArcade("platformer");
    expect(validLevel({ ...level, enemies: [650] })).toBe(false);
    expect(validLevel({ ...level, enemies: [480, 480] })).toBe(false);
    expect(validLevel({ ...level, exit: 2055 })).toBe(false);
    expect(validLevel({ ...level, platforms: [], enemies: [] })).toBe(true);
  });

  it("checks different terrain sections and identifies a collectible above the verified jump envelope", () => {
    for (const route of ["classic", "ridge", "viaduct"] as const) {
      const level = { ...createArcade("platformer"), route, enemies: [], platforms: [], pickups: ["Marker"] };
      expect(unreachableTargets(level)).toEqual([]);
      expect(unreachableTargets({ ...level, platforms: [{ x: 136, y: 252, width: 60 }] })).toEqual(["Marker"]);
    }
  });

  it("keeps each difficulty playable and honors local goal and patrol directives", () => {
    for (const difficulty of ["easy", "normal", "hard"] as const) {
      expect(validLevel(createArcade("platformer", difficulty))).toBe(true);
      expect(validLevel(createArcade("run-and-gun", difficulty))).toBe(true);
    }
    const level = createArcade("run-and-gun", "hard", "auto", "Sky relay\nObjective: Reach the tower.\nPatrols: 2\nCollectible: A lantern");
    expect(level.objective).toBe("Reach the tower.");
    expect(level.enemies).toHaveLength(2);
    expect(level.pickups).toEqual(["A lantern"]);
  });
});
