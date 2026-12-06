// Deterministic, composable game rules used by both the browser and the build validator.
export const DIRECTIONS = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };
const same = (a, b) => a.x === b.x && a.y === b.y;
const distance = (a, b) => Math.abs(a.x - b.x) + Math.abs(a.y - b.y);
const end = { x: 16, y: 6 };
const start = { x: 2, y: 6 };
const lanes = [3, 6, 9];
const supplyCells = [[5, 6], [8, 6], [11, 6], [13, 6], [15, 6]];
const COMBAT = new Set(["tactical", "lanes", "royale", "extraction", "hero"]);
const EXIT = new Set(["tactical", "extraction", "hero"]);
const finished = (state) => state.status !== "playing";

function actor(x, y, hp = 2, team = "rival", label = "") {
  return { x, y, hp, team, label };
}

function startingActors(spec) {
  switch (spec.mode) {
    case "tactical": return [actor(11, 6), actor(13, 6), actor(14, 7)];
    case "hero": return [actor(12, 6, 3), actor(14, 5)];
    case "royale": return [actor(8, 6), actor(12, 7), actor(14, 5), actor(15, 6)];
    case "extraction": return [actor(9, 7), actor(13, 5), actor(15, 6)];
    case "lanes": return lanes.map((y) => actor(14, y, 3, "tower", "Tower"));
    default: return [];
  }
}

function startingItems(spec) {
  const points = supplyCells.slice(0, spec.target);
  if (spec.mode === "delivery") return points.map(([x, y], i) => ({ x, y, kind: "waypoint", order: i }));
  if (spec.mode === "craft") {
    return points.map(([x, y]) => ({ x, y, kind: "material" }));
  }
  if (spec.mode === "extraction") return points.map(([x, y]) => ({ x, y, kind: "loot" }));
  if (spec.mode === "royale") return [[5, 6], [9, 6], [12, 6]].map(([x, y]) => ({ x, y, kind: "loot" }));
  return [];
}

export function startScenario(spec, kit = "dash") {
  const shared = { status: "playing", tick: 0, message: "Start in " + spec.zone + "." };
  if (spec.mode === "idle") return { ...shared, points: 0, earned: 0, level: 0 };
  if (spec.mode === "deck") {
    return { ...shared, maxHealth: 30, health: 30, deck: spec.cards, cursor: 4, hand: spec.cards.slice(0, 4),
      energy: 3, guard: 0, encounter: 1, enemy: 12, reward: false, turn: 0 };
  }
  return { ...shared, player: { ...start, hp: 16 }, actors: startingActors(spec), items: startingItems(spec),
    aim: { x: 5, y: 6 }, stock: 0, score: 0, ammo: 5, cooldown: 0, kit, shield: 0, zone: 10,
    captured: 0, round: 1, defenses: [], traveled: 0, speed: 0, wave: 0, pulse: null };
}

function passable(spec, state, cell) {
  return spec.tiles[cell.y]?.[cell.x] === "." && state.defenses.every((wall) => !same(cell, wall));
}

function directionTarget(point, direction) {
  const shift = DIRECTIONS[direction] ?? [0, 0];
  return { x: point.x + shift[0], y: point.y + shift[1] };
}

function moveToward(spec, state, point, destination) {
  const moves = Object.keys(DIRECTIONS).map((direction) => ({ direction, cell: directionTarget(point, direction) }));
  return moves.filter(({ cell }) => passable(spec, state, cell))
    .sort((a, b) => distance(a.cell, destination) - distance(b.cell, destination))[0]?.direction;
}

function clearLine(spec, state, from, to) {
  const steps = Math.max(Math.abs(to.x - from.x), Math.abs(to.y - from.y));
  for (let i = 1; i <= steps; i++) {
    const cell = { x: Math.round(from.x + (to.x - from.x) * i / steps), y: Math.round(from.y + (to.y - from.y) * i / steps) };
    if (!passable(spec, state, cell)) return false;
  }
  return true;
}

function applyFire(spec, next, input) {
  if (!COMBAT.has(spec.mode)) return;
  if (input.reload) {
    next.ammo = 5;
    next.message = "Energy cell reloaded.";
  }
  if (!input.fire) return;
  if (next.ammo === 0) { next.message = "Reload the energy cell."; return; }
  next.ammo--;
  const target = next.actors.find((item) => item.team !== "ally" && same(item, next.aim));
  if (target && distance(next.player, target) <= 7 && clearLine(spec, next, next.player, target)) {
    target.hp--;
    next.message = (target.label || spec.opponent) + (target.hp ? " hit." : " cleared.");
    next.pulse = { from: { ...next.player }, to: { ...target } };
    if (target.hp === 0) {
      next.score++;
      if (target.team === "tower") next.captured++;
    }
  }
}

function pickItem(spec, next) {
  const index = next.items.findIndex((item) => distance(item, next.player) <= 1 &&
    (item.kind !== "waypoint" || item.order === next.traveled));
  if (index < 0) return;
  const [item] = next.items.splice(index, 1);
  if (item.kind === "waypoint") {
    next.traveled++;
    next.message = "Checkpoint " + next.traveled + " reached.";
  } else {
    next.stock += item.kind === "material" ? 2 : 1;
    if (spec.mode === "royale") next.ammo = 5;
    next.message = spec.collectible + " collected.";
  }
}

function enemyTurn(spec, next) {
  if (spec.mode === "lanes" && next.tick % 8 === 1) {
    lanes.forEach((y) => next.actors.push(actor(2, y, 2, "ally", "Scout")));
    next.wave++;
  }
  if (spec.mode === "craft" && next.tick % 11 === 0) {
    next.actors.push(actor(end.x, 5 + next.wave % 3, 2, "rival"));
    next.wave++;
  }
  for (const [index, bot] of next.actors.entries()) {
    if (bot.hp <= 0) continue;
    if (bot.team === "ally") {
      const tower = next.actors.find((item) => item.team === "tower" && item.hp > 0 && item.y === bot.y);
      if (!tower) { bot.hp = 0; continue; }
      if (distance(bot, tower) <= 2) {
        if (next.tick % 3 === 0) tower.hp--;
        if (tower.hp === 0) next.captured++;
      } else {
        const direction = moveToward(spec, next, bot, tower);
        if (direction) Object.assign(bot, directionTarget(bot, direction));
      }
      continue;
    }
    if (spec.mode === "royale" && next.tick % 6 === 0 && distance(bot, { x: 9, y: 6 }) > next.zone) bot.hp--;
    if (spec.mode === "craft") {
      const wall = next.defenses.find((item) => distance(item, bot) <= 1);
      if (wall) {
        if (next.tick % 4 === 0) wall.hp--;
      } else if (next.tick % 3 === 0 && distance(bot, next.player) > 1) {
        const direction = moveToward(spec, next, bot, next.player);
        if (direction) Object.assign(bot, directionTarget(bot, direction));
      }
    } else if (bot.team === "rival" && spec.mode !== "tactical" && next.tick % 4 === index % 4 &&
               distance(bot, next.player) > 3) {
      const direction = moveToward(spec, next, bot, next.player);
      if (direction) Object.assign(bot, directionTarget(bot, direction));
    }
    if (next.tick % 9 === index % 9 && next.shield === 0 && distance(bot, next.player) <= 4 &&
        clearLine(spec, next, bot, next.player)) next.player.hp--;
  }
  next.actors = next.actors.filter((bot) => bot.hp > 0);
  next.defenses = next.defenses.filter((wall) => wall.hp > 0);
}

function arenaStep(spec, state, input) {
  const next = { ...state, tick: state.tick + 1, player: { ...state.player },
    actors: state.actors.map((a) => ({ ...a })), items: [...state.items],
    defenses: state.defenses.map((wall) => ({ ...wall })), cooldown: Math.max(0, state.cooldown - 1),
    shield: Math.max(0, state.shield - 1), pulse: null };
  if (spec.mode === "delivery") next.speed = input.move ? Math.min(3, state.speed + 1) : Math.max(0, state.speed - 1);
  const reaches = directionTarget(next.player, input.move);
  if (passable(spec, next, reaches)) {
    Object.assign(next.player, reaches);
    if (spec.mode === "delivery" && next.speed === 3 && !input.interact) {
      const ahead = directionTarget(next.player, input.move);
      if (passable(spec, next, ahead)) Object.assign(next.player, ahead);
    }
  } else if (spec.mode === "delivery") next.speed = 0;
  if (input.aim) next.aim = input.aim;
  else if (input.move) next.aim = directionTarget(next.player, input.move);
  if (input.ability && next.cooldown === 0 && ["hero", "lanes"].includes(spec.mode)) {
    next.cooldown = next.kit === "shield" ? 14 : 12;
    if (next.kit === "shield") {
      next.shield = 8;
      next.message = "Barrier active.";
    } else if (input.move) {
      for (let step = 0; step < 2; step++) {
        const target = directionTarget(next.player, input.move);
        if (passable(spec, next, target)) Object.assign(next.player, target);
      }
      next.message = "Dash used.";
    }
  }
  if (input.interact) pickItem(spec, next);
  if (input.build && spec.mode === "craft" && next.stock >= 2 && distance(next.player, next.aim) === 1 &&
      passable(spec, next, next.aim)) {
    next.stock -= 2;
    next.defenses.push({ ...next.aim, hp: 3 });
    next.captured++;
    next.message = "Barricade crafted.";
  }
  if (spec.mode === "royale") {
    next.zone = Math.max(3, 10 - Math.floor(next.tick / 10));
    if (next.tick % 4 === 0 && distance(next.player, { x: 9, y: 6 }) > next.zone) next.player.hp--;
  }
  applyFire(spec, next, input);
  enemyTurn(spec, next);
  if (next.player.hp <= 0) return { ...next, status: "lost", message: "Run ended. Try a new route." };
  if (input.interact && EXIT.has(spec.mode) && distance(next.player, end) <= 1) {
    if (spec.mode === "tactical") {
      if (next.actors.length) {
        next.message = "Clear all defending sentries to secure the relay.";
        return next;
      }
      if (next.round < spec.target) {
        return { ...startScenario(spec, next.kit), round: next.round + 1, captured: next.captured + 1, message: "Round secured." };
      }
      next.captured++;
    }
    if (spec.mode === "extraction" && next.stock < spec.target) {
      next.message = "Recover the remaining cargo before extracting.";
      return next;
    }
    next.status = "won";
  }
  if ((spec.mode === "royale" && !next.actors.length) ||
      (spec.mode === "lanes" && next.captured >= lanes.length) ||
      (spec.mode === "craft" && next.captured >= spec.target && next.wave > 0) ||
      (spec.mode === "delivery" && next.traveled >= spec.target)) next.status = "won";
  if (next.status === "won") next.message = "Objective complete.";
  return next;
}

function idleStep(spec, state, input) {
  const next = { ...state, tick: state.tick + 1 };
  const earned = (input.tap ? 1 : 0) + (next.tick % 2 === 0 ? state.level : 0);
  next.points += earned;
  next.earned += earned;
  const cost = 4 + 3 * next.level;
  if (input.upgrade && next.points >= cost) {
    next.points -= cost;
    next.level++;
    next.message = spec.collectible + " machine upgraded.";
  }
  if (next.earned >= spec.target * 8 + 12 && next.level > 0) {
    next.status = "won";
    next.message = "Objective complete.";
  }
  return next;
}

export function enemyIntent(state) { return [4, 6, 2][state.turn % 3] + (state.encounter - 1); }

function drawCards(next, amount) {
  for (let i = 0; i < amount && next.hand.length < 6; i++) {
    next.hand.push(next.deck[next.cursor % next.deck.length]);
    next.cursor++;
  }
}

function deckStep(spec, state, input) {
  const next = { ...state, tick: state.tick + 1, hand: [...state.hand], deck: [...state.deck] };
  if (state.reward) {
    if (input.card === 0 || input.card === 1) {
      const reward = state.deck.find((card) => card.effect === (input.card === 0 ? "strike" : "guard"));
      next.deck.push({ ...reward, power: reward.power + 2, name: reward.name + " +" });
      next.reward = false;
      next.encounter++;
      next.enemy = 12 + next.encounter * 2;
      next.turn = 0;
      next.energy = 3;
      next.hand = [];
      drawCards(next, 4);
      next.message = "Card added. Next encounter.";
    }
    return next;
  }

  if (input.endTurn) {
    next.health -= Math.max(0, enemyIntent(state) - next.guard);
    next.guard = 0;
    next.energy = 3;
    next.turn++;
    next.hand = [];
    drawCards(next, 4);
    if (next.health <= 0) {
      next.status = "lost";
      next.message = "Deck defeated.";
    }
  } else if (input.card !== undefined) {
    const card = next.hand[input.card];
    if (!card || card.cost > next.energy) return next;
    next.hand.splice(input.card, 1);
    next.energy -= card.cost;
    if (card.effect === "strike") next.enemy -= card.power;
    else if (card.effect === "guard") next.guard += card.power;
    else if (card.effect === "heal") next.health = Math.min(next.maxHealth, next.health + card.power);
    else if (card.effect === "draw") drawCards(next, Math.min(3, card.power));
    next.message = card.name + " played.";
    if (next.enemy <= 0) {
      if (next.encounter >= spec.target) {
        next.status = "won";
        next.message = "Objective complete.";
      } else {
        next.reward = true;
        next.message = "Choose a card reward.";
      }
    }
  }
  return next;
}

export function advanceScenario(spec, state, input = {}) {
  if (finished(state)) return state;
  if (spec.mode === "idle") return idleStep(spec, state, input);
  if (spec.mode === "deck") return deckStep(spec, state, input);
  return arenaStep(spec, state, input);
}

function pathDirection(spec, state, goal) {
  const queue = [{ cell: state.player, action: undefined }];
  const seen = new Set();
  for (let i = 0; i < queue.length; i++) {
    const { cell, action } = queue[i];
    if (distance(cell, goal) <= 1) return action;
    for (const direction of Object.keys(DIRECTIONS)) {
      const next = directionTarget(cell, direction), key = next.x + "," + next.y;
      if (seen.has(key) || !passable(spec, state, next)) continue;
      seen.add(key);
      queue.push({ cell: next, action: action ?? direction });
    }
  }
}

function arenaPilot(spec, state) {
  const target = state.items.find((item) => item.kind !== "waypoint" || item.order === state.traveled);
  const enemy = state.actors.find((bot) => bot.team !== "ally" && distance(bot, state.player) <= 7 &&
    clearLine(spec, state, state.player, bot));
  if (enemy && COMBAT.has(spec.mode)) return state.ammo ? { aim: enemy, fire: true } : { reload: true };
  if (spec.mode === "craft" && state.stock >= 2 && state.captured < spec.target) {
    const aim = [directionTarget(state.player, "up"), directionTarget(state.player, "down")].find((cell) => passable(spec, state, cell));
    if (aim) return { aim, build: true };
  }
  const objective = spec.mode === "lanes" || spec.mode === "royale" ? state.actors.find((bot) => bot.team !== "ally") ?? end : end;
  const goal = target ?? objective;
  const move = pathDirection(spec, state, goal);
  return { move, interact: target?.kind === "waypoint" || !move, ability: spec.mode === "hero" || spec.mode === "lanes" };
}

export function verifyScenario(spec) {
  let state = startScenario(spec, "shield"), passive = false, playedCards = 0, rewards = 0;
  const features = new Set();
  for (let step = 0; step < 650 && !finished(state); step++) {
    let input;
    if (spec.mode === "idle") input = { tap: state.level === 0, upgrade: state.level === 0 };
    else if (spec.mode === "deck") {
      if (state.reward) { input = { card: 0 }; rewards++; }
      else {
        const available = state.hand.map((card, index) => ({ ...card, index })).filter((card) => card.cost <= state.energy);
        const attack = available.filter((card) => card.effect === "strike").sort((a, b) => b.power - a.power)[0];
        const defend = state.guard < enemyIntent(state) ? available.find((card) => card.effect === "guard") : null;
        const heal = state.health <= state.maxHealth - 8 ? available.find((card) => card.effect === "heal") : null;
        const card = (attack?.power >= state.enemy ? attack : null) ??
          (state.health < 13 ? heal ?? defend : null) ?? attack ?? heal ?? defend ??
          available.find((entry) => entry.effect === "draw");
        input = card ? { card: card.index } : { endTurn: true };
        if (card) playedCards++;
      }
    } else input = arenaPilot(spec, state);
    const next = advanceScenario(spec, state, input);
    if (!input.tap && spec.mode === "idle" && next.earned > state.earned) passive = true;
    if (next.ammo > state.ammo && input.reload) features.add("reload");
    if (next.cooldown > state.cooldown) features.add("ability");
    if (next.zone < state.zone) features.add("zone");
    if (next.wave > state.wave) features.add("waves");
    if (next.stock > state.stock) features.add("loot");
    if (next.defenses?.length > state.defenses?.length) features.add("build");
    state = next;
  }
  if (state.status !== "won") throw new Error("The " + spec.mode + " scenario could not complete its objective.");
  const required = { tactical: ["reload"], lanes: ["waves", "ability"], royale: ["zone", "loot"], extraction: ["loot"],
    hero: ["ability"], craft: ["build", "loot", "waves"] }[spec.mode] ?? [];
  if (required.some((name) => !features.has(name))) throw new Error("The scenario did not exercise its required mechanics.");
  if (spec.mode === "idle" && !passive) throw new Error("The idle income did not advance the game.");
  if (spec.mode === "deck" && (!playedCards || !rewards)) throw new Error("The deck battle did not exercise cards and rewards.");
  if (spec.mode === "delivery" && state.traveled !== spec.target) throw new Error("A delivery checkpoint was skipped.");
  if (startScenario(spec).status !== "playing") throw new Error("The scenario could not restart.");
  return { mode: spec.mode, checks: [...features], playedCards, rewards, passive };
}
