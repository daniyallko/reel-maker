// Pure game rules shared by the browser player and the generation worker.
export const ACTIONS = ["right", "left", "up", "down", "jumpRight", "jumpLeft", "interact", "fire", "wait"];
const HORIZONTAL = { right: 1, left: -1, jumpRight: 1, jumpLeft: -1 };
const PICKUP = 1, SALE = 2, RESCUE = 4, SWITCH = 8, SWIM = 16, OXYGEN = 32, FIRE = 64, JUMP = 128, MOVING = 256;
const needsInteraction = new Set(["pickup", "shop", "escort", "switch"]);
const TICK_MS = 120;
export const TICK = TICK_MS;
const featureMask = { jump: JUMP, swim: SWIM, oxygen: OXYGEN, inventory: PICKUP, shop: SALE,
  escort: RESCUE, switch: SWITCH, shoot: FIRE, moving_platform: MOVING, timer: 0 };

export function startGame(game) {
  const health = { easy: 5, normal: 4, hard: 3 }[game.difficulty];
  return { room: 0, x: 1, y: 6, face: 1, rise: 0, health, oxygen: 64, inventory: 0, coins: 0,
    visited: 0, touched: 0, clock: 0, flags: 0, deaths: 0, checkpoint: null, following: false,
    completed: false, message: game.rooms[0].guidance };
}

function tile(room, x, y) {
  return room.grid[y]?.[x] ?? ".";
}

function solid(room, x, y, clock) {
  if (x < 0 || x >= room.grid[0].length || y < 0) return true;
  return tile(room, x, y) === "#" ||
    (clock % 8 < 4 ? tile(room, x, y) === "=" : tile(room, x, y + 1) === "=");
}

function nearby(entity, x, y, radius = 1) {
  return Math.abs(entity.x - x) + Math.abs(entity.y - y) <= radius;
}

function advanceEntity(next, entity, index, action) {
  const mask = 1 << index;
  if (next.visited & mask) return;
  if (entity.kind === "enemy" && action === "fire" && Math.abs(entity.y - next.y) <= 2 &&
      (entity.x === next.x || Math.sign(entity.x - next.x) === next.face) && Math.abs(entity.x - next.x) <= 5) {
    next.visited |= mask;
    next.flags |= FIRE;
    next.message = entity.label + " cleared.";
    return;
  }
  if (!nearby(entity, next.x, next.y)) return;
  if (entity.kind === "checkpoint") {
    next.visited |= mask;
    next.checkpoint = { x: next.x, y: next.y, visited: next.visited, inventory: next.inventory, coins: next.coins, following: next.following };
    next.message = entity.label + " checkpoint reached.";
    return;
  }
  if (entity.kind === "enemy" && entity.x === next.x && entity.y === next.y) {
    if (next.clock % 3 === 0) next.health -= 1;
    return;
  }
  if (action !== "interact" || !needsInteraction.has(entity.kind)) return;
  if (entity.kind === "shop" && next.inventory === 0) {
    next.message = "Bring goods to " + entity.label + ".";
    return;
  }
  next.visited |= mask;
  next.message = entity.label;
  if (entity.kind === "pickup") {
    next.inventory += 1;
    next.flags |= PICKUP;
  } else if (entity.kind === "shop") {
    next.inventory -= 1;
    next.coins += 1;
    next.flags |= SALE;
    next.message += " paid one coin.";
  } else if (entity.kind === "escort") {
    next.following = true;
    next.flags |= RESCUE;
    next.message += " is following.";
  } else {
    next.flags |= SWITCH;
    next.message += " activated.";
  }
}

export function stepGame(game, state, action) {
  if (state.completed) return state;
  const next = { ...state, clock: state.clock + 1 };
  const room = game.rooms[next.room];
  const dx = HORIZONTAL[action] ?? 0;
  if (dx) next.face = dx;
  const water = game.features.includes("swim") && tile(room, next.x, next.y) === "~";
  const grounded = solid(room, next.x, next.y + 1, next.clock);
  const jump = action === "up" || action === "jumpLeft" || action === "jumpRight";
  if (water) {
    next.flags |= SWIM;
    const dy = action === "down" ? 1 : jump ? -1 : 0;
    if (!solid(room, next.x, next.y + dy, next.clock)) next.y += dy;
    next.rise = 0;
  } else if (jump && grounded && next.rise === 0) {
    next.rise = 3;
    next.flags |= JUMP;
  }

  if (next.rise > 0) {
    if (!solid(room, next.x, next.y - 1, next.clock)) next.y -= 1;
    next.rise -= 1;
  }
  if (!solid(room, next.x + dx, next.y, next.clock)) next.x += dx;
  if (!water && next.rise === 0 && !solid(room, next.x, next.y + 1, next.clock) &&
      tile(room, next.x, next.y) !== "~") next.y += 1;
  if (tile(room, next.x, next.y + 1) === "=" || tile(room, next.x, next.y + 2) === "=") next.flags |= MOVING;

  if (game.features.includes("oxygen")) {
    const underwater = tile(room, next.x, next.y) === "~" && next.y >= 7;
    if (underwater) next.oxygen -= 1;
    else if (next.oxygen < 64) { next.flags |= OXYGEN; next.oxygen = 64; }
  }

  if (tile(room, next.x, next.y) === "^") {
    if (next.clock % 2 === 0) next.health -= 1;
    next.message = "Mind the hazard.";
  }
  const effectiveAction = action === "fire" && !game.features.includes("shoot") ? "wait" : action;
  room.entities.forEach((entity, i) => advanceEntity(next, entity, i, effectiveAction));

  if (next.y >= room.grid.length || next.health <= 0 || next.oxygen <= 0) {
    const recovery = next.checkpoint ?? { x: 1, y: 6, visited: 0, inventory: state.enteredInventory ?? 0,
      coins: state.enteredCoins ?? 0, following: false };
    return { ...next, ...recovery, health: startGame(game).health, oxygen: 64, rise: 0,
      deaths: state.deaths + 1, message: "Recovered at " + (next.checkpoint ? "the checkpoint." : "the start.") };
  }

  const exit = room.entities.at(-1);
  if (action === "interact" && nearby(exit, next.x, next.y)) {
    const outstanding = room.entities.findIndex((entity, index) => needsInteraction.has(entity.kind) && !(next.visited & (1 << index)));
    const elapsed = next.clock * TICK_MS;
    if (outstanding >= 0) next.message = "Complete " + room.entities[outstanding].label + " before leaving.";
    else if (next.room === game.rooms.length - 1 && game.timer_seconds && elapsed < game.timer_seconds * 1000) {
      next.message = "Hold out for " + Math.ceil(game.timer_seconds - elapsed / 1000) + " more seconds.";
    } else if (next.room === game.rooms.length - 1) {
      next.completed = true;
      next.message = game.objective + " Complete.";
    } else {
      const roomIndex = next.room + 1;
      return { ...next, room: roomIndex, x: 1, y: 6, rise: 0, visited: 0, clock: 0, checkpoint: null,
        following: false, enteredInventory: next.inventory, enteredCoins: next.coins, message: game.rooms[roomIndex].guidance };
    }
  }
  return next;
}

function stateKey(state, room, timer, moving) {
  const timed = timer ? Math.min(state.clock, timer) : 0;
  const oxygen = Math.floor(state.oxygen / 4);
  return [state.x, state.y, state.rise, state.face, state.visited, state.health, oxygen,
    state.inventory, state.coins, state.flags, timed, moving ? state.clock % 8 : 0,
    room.entities.some((item) => item.kind === "enemy") ? state.clock % 3 : 0].join("/");
}

function searchRoom(game, initial) {
  const room = game.rooms[initial.room];
  const queue = [initial];
  const seen = new Set();
  const moving = room.grid.some((line) => line.includes("="));
  // The survival objective holds near the exit after navigation; search stays independent of the countdown.
  const timedGame = game.timer_seconds ? { ...game, timer_seconds: null } : game;
  const actions = game.features.includes("shoot") ? ACTIONS : ACTIONS.filter((action) => action !== "fire");
  const required = game.features.reduce((mask, feature) => {
    const local = (feature === "swim" || feature === "oxygen") ? room.grid.some((line) => line.includes("~")) :
      feature === "shoot" ? room.entities.some((entity) => entity.kind === "enemy") :
      feature === "moving_platform" ? moving : initial.room === game.rooms.length - 1;
    return local ? mask | featureMask[feature] : mask;
  }, 0);
  for (let i = 0; i < queue.length && i < 45_000; i++) {
    const state = queue[i];
    for (const action of actions) {
      const next = stepGame(timedGame, state, action);
      if (next.deaths > state.deaths) continue;
      if (next.completed || next.room !== initial.room) {
        if ((next.flags & required) === required) return { leaving: state, action };
        continue;
      }
      const key = stateKey(next, room, 0, moving);
      if (!seen.has(key)) {
        seen.add(key);
        queue.push(next);
      }
    }
  }
  throw new Error("No winning route was found through " + room.name + ".");
}

export function verifyGame(game) {
  let state = startGame(game);
  for (let i = 0; i < game.rooms.length; i++) {
    const result = searchRoom(game, state);
    state = result.leaving;
    if (game.timer_seconds && i === game.rooms.length - 1) {
      const deaths = state.deaths;
      while (state.clock * TICK_MS < game.timer_seconds * 1000) {
        state = stepGame(game, state, "wait");
        if (state.deaths !== deaths) throw new Error("The survival objective has no safe finishing position.");
      }
    }
    state = stepGame(game, state, result.action);
  }
  if (!state.completed) throw new Error("The route did not satisfy the final objective.");
  const exercised = game.features.filter((feature) => !featureMask[feature] || (state.flags & featureMask[feature]));
  const missing = game.features.filter((feature) => !exercised.includes(feature));
  if (missing.length) throw new Error("The winning route did not exercise " + missing.join(", ") + ".");
  const initial = startGame(game);
  const recovered = stepGame(game, { ...initial, health: 0 }, "wait");
  if (recovered.deaths !== 1 || recovered.x !== initial.x || recovered.health !== initial.health || startGame(game).completed) {
    throw new Error("Failure recovery or restart did not pass.");
  }
  return { rooms: game.rooms.length, exercised, ticks: state.clock, coins: state.coins };
}
