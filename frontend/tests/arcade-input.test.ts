import { describe, expect, it } from "vitest";
import { readArcadeController } from "@/lib/arcade-input";

function pad(index: number, axes: number[] = [], pressed: number[] = [], mapping: GamepadMappingType = "standard") {
  return { index, connected: true, mapping, axes, buttons: Array.from({ length: 17 }, (_, i) => ({
    pressed: pressed.includes(i), touched: false, value: Number(pressed.includes(i)),
  })) };
}

describe("arcade gamepad mapping", () => {
  it("ignores stick drift and prefers the D-pad when a direction is pressed", () => {
    expect(readArcadeController([null, pad(1, [-.19])], null).input?.actions).toEqual([]);
    expect(readArcadeController([pad(0, [1], [14])], null).input?.actions).toEqual(["left"]);
    expect(readArcadeController([pad(0, [.6], [0, 7, 9])], null).input).toEqual({
      index: 0, actions: ["right", "jump", "fire"], menu: true,
    });
  });

  it("selects an active controller without merging different players' actions", () => {
    const idle = pad(0);
    const moving = pad(1, [], [15]);
    expect(readArcadeController([idle, moving], 0).input?.index).toBe(1);
    expect(readArcadeController([pad(0, [], [0]), moving], 1).input?.actions).toEqual(["right"]);
  });

  it("detects disconnection and only accepts the standard layout", () => {
    expect(readArcadeController([null, { ...pad(1), connected: false }], 1)).toEqual({ status: "waiting", input: undefined });
    expect(readArcadeController([pad(0, [1], [0], "")], null)).toEqual({ status: "unmapped", input: undefined });
  });
});
