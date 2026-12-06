import type { Action } from "./arcade-engine";

export const ARCADE_KEYS: Readonly<Partial<Record<string, Action>>> = {
  ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right",
  Space: "jump", ArrowUp: "jump", KeyW: "jump", KeyX: "fire", KeyJ: "fire",
};

type Pad = Pick<Gamepad, "index" | "connected" | "mapping" | "axes" | "buttons">;
export type ControllerStatus = "waiting" | "connected" | "unmapped" | "unavailable";

function standardInput(pad: Pad) {
  const pressed = (button: number) => pad.buttons[button]?.pressed === true;
  const axis = pad.axes[0] ?? 0;
  const left = pressed(14);
  const right = pressed(15);
  const actions: Action[] = [];
  if (left || (!right && axis < -.28)) actions.push("left");
  if (right || (!left && axis > .28)) actions.push("right");
  if (pressed(0)) actions.push("jump");
  if (pressed(2) || pressed(7)) actions.push("fire");
  return { index: pad.index, actions, menu: pressed(9) };
}

export function readArcadeController(pads: readonly (Pad | null)[], selected: number | null) {
  const connected = pads.filter((pad): pad is Pad => !!pad?.connected);
  const standard = connected.filter((pad) => pad.mapping === "standard").map(standardInput);
  const previous = standard.find((pad) => pad.index === selected);
  const active = (pad: ReturnType<typeof standardInput>) => pad.menu || pad.actions.length > 0;
  const input = previous && active(previous) ? previous : standard.find(active) ?? previous ?? standard[0];
  const status: ControllerStatus = input ? "connected" : connected.length ? "unmapped" : "waiting";
  return { status, input };
}
