// Fixed-timestep race rules shared by the live player and backend verification.
export const RACE_STEP = 1 / 60;
const GEARS = [.32, .49, .67, .84, 1];
const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
const wrap = (n, size) => (n % size + size) % size;
const angleDifference = (a, b) => wrap(a - b + Math.PI, Math.PI * 2) - Math.PI;
const START_SEQUENCE = 2.4;

export function prepareRace(race) {
  let length = 0;
  const edges = race.centerline.map((point, i) => {
    const next = race.centerline[(i + 1) % race.centerline.length];
    const size = Math.hypot(next.x - point.x, next.y - point.y);
    if (size < .5) throw new Error("The circuit has overlapping control points.");
    const edge = { ...point, size, start: length, dx: (next.x - point.x) / size, dy: (next.y - point.y) / size };
    length += size;
    return edge;
  });
  const surfaceFor = (i) => race.sectors[Math.floor(i * race.sectors.length / edges.length)].surface;
  return { length, edges: edges.map((edge, i) => {
    const previous = edges[(i + edges.length - 1) % edges.length];
    const following = edges[(i + 1) % edges.length];
    const angle = Math.atan2(edge.dy, edge.dx);
    const curve = angleDifference(Math.atan2(following.dy, following.dx), Math.atan2(previous.dy, previous.dx)) /
      ((previous.size + following.size) / 2 + edge.size);
    return { ...edge, angle, curve, surface: surfaceFor(i), sector: Math.floor(i * race.sectors.length / edges.length) };
  }) };
}

export function pointOnRace(track, distance, lane = 0) {
  const target = wrap(distance, track.length);
  let left = 0, right = track.edges.length - 1;
  while (left < right) {
    const middle = Math.ceil((left + right) / 2);
    if (track.edges[middle].start <= target) left = middle;
    else right = middle - 1;
  }
  const edge = track.edges[left], forward = target - edge.start;
  return { x: edge.x + edge.dx * forward - edge.dy * lane, y: edge.y + edge.dy * forward + edge.dx * lane,
    angle: edge.angle, curve: edge.curve, surface: edge.surface, sector: edge.sector };
}

function racer(id, name, car, profile, progress, lane) {
  return { id, name, car, profile, progress, lane, lateralSpeed: 0, speed: 0, gear: 1,
    lapStarted: null, lapTimes: [], finish: null, drift: false, contact: false };
}

export function startRace(race, car = 0) {
  const total = race.rivals.length;
  const drivers = [racer("player", "You", car, "balanced", -22 - total * 26, race.width * (total % 2 ? .19 : -.19))];
  race.rivals.forEach((rival, i) => {
    drivers.push(racer("rival-" + i, rival.name, rival.car, rival.pace, -22 - i * 26, race.width * (i % 2 ? .19 : -.19)));
  });
  return { elapsed: -START_SEQUENCE, drivers };
}

function automaticGear(driver, topSpeed) {
  const gear = driver.gear;
  if (gear < 5 && driver.speed > topSpeed * GEARS[gear-1] * .92) return gear + 1;
  if (gear > 1 && driver.speed < topSpeed * GEARS[gear-2] * .77) return gear - 1;
  return gear;
}

function drive(race, track, driver, input, clock, dt) {
  const car = race.garage[driver.car];
  const road = pointOnRace(track, driver.progress, driver.lane);
  const steer = clamp(input.steer ?? 0, -1, 1);
  const throttle = clamp(input.throttle ?? 0, 0, 1);
  const brake = clamp(input.brake ?? 0, 0, 1);
  const gear = input.automatic === false
    ? clamp(driver.gear + (input.shift ?? 0), 1, 5) : automaticGear(driver, car.top_speed);
  const offRoad = Math.abs(driver.lane) > race.width / 2;
  const grip = car.grip * (offRoad ? .57 : road.surface === "wet" ? .72 : road.surface === "gravel" ? .83 : 1);
  const drifting = driver.speed > 58 && input.drift === true && Math.abs(steer) > .16;
  const top = car.top_speed * GEARS[gear - 1];
  const torque = clamp((top - driver.speed) / 29, 0, 1) * (1.15 - (gear - 1) * .09);
  const drag = 9 + driver.speed * (offRoad ? .51 : .035) + (drifting ? 29 : 0);
  const acceleration = car.acceleration * throttle * torque - 248 * brake - drag;
  let speed = Math.max(0, driver.speed + acceleration * dt);
  const corner = clamp(road.curve * speed * speed * .43, -330, 330);
  const steering = steer * speed * car.handling * (drifting ? 4.4 : 5.8) * grip;
  const retention = drifting ? 2.6 : 7.8;
  let lateralSpeed = driver.lateralSpeed + (steering - corner - driver.lateralSpeed * retention) * dt;
  const limit = race.width * .72;
  const projected = driver.lane + lateralSpeed * dt;
  const lane = clamp(projected, -limit, limit);
  if (projected !== lane) { speed *= .82; lateralSpeed *= -.35; }
  const progress = driver.progress + speed * dt * (drifting ? .985 : 1);
  const lapStarted = driver.lapStarted ?? (progress >= 0 ? clock : null);
  let lapTimes = driver.lapTimes;
  const crossedLap = progress >= track.length && Math.floor(progress / track.length) > Math.floor(driver.progress / track.length);
  if (crossedLap && lapStarted !== null) {
    lapTimes = [...lapTimes, clock - lapStarted - lapTimes.reduce((sum, value) => sum + value, 0)];
  }
  return { ...driver, progress, lane, lateralSpeed, speed, gear, lapStarted, lapTimes,
    drift: drifting, contact: projected !== lane, finish: progress >= race.laps * track.length ? clock : null };
}

const PACES = {
  balanced: [.89, 0], aggressive: [.94, -.13], technical: [.86, .12], sprinter: [.92, .22],
};
const DIFFICULTY = { easy: .87, normal: .97, hard: 1.05 };

function routeInput(race, track, driver, drivers, pace, difficulty, skilled = false) {
  const car = race.garage[driver.car];
  const distance = Math.max(30, driver.speed * .39);
  const here = pointOnRace(track, driver.progress);
  const ahead = pointOnRace(track, driver.progress + distance);
  const bend = Math.max(Math.abs(here.curve), Math.abs(ahead.curve));
  const friction = here.surface === "wet" ? .72 : here.surface === "gravel" ? .83 : 1;
  const speedLimit = Math.sqrt((skilled ? 280 : 142) * car.grip * friction / Math.max(bend, .001));
  let targetSpeed = Math.min(car.top_speed * pace[0] * difficulty, speedLimit);
  let targetLane = pace[1] * race.width;
  const slower = drivers.find((other) => other.id !== driver.id && !other.finish &&
    wrap(other.progress - driver.progress, track.length) < 75 && wrap(other.progress - driver.progress, track.length) > 3 &&
    Math.abs(other.lane - driver.lane) < race.width * .33 && driver.speed + 18 > other.speed);
  if (slower) {
    const side = slower.lane >= 0 ? -1 : 1;
    targetLane = side * race.width * .31;
    if (Math.abs(slower.lane - driver.lane) < 15 && wrap(slower.progress - driver.progress, track.length) < 27) {
      targetSpeed = Math.min(targetSpeed, slower.speed + 10);
    }
  }
  const correction = here.curve * driver.speed * driver.speed * .43;
  const desired = (targetLane - driver.lane) * 1.9;
  const steer = (desired * 7.8 + correction) / Math.max(1, driver.speed * car.handling * 5.8 * car.grip * friction);
  return {
    throttle: clamp((targetSpeed - driver.speed) / 23 + .25, 0, 1), brake: clamp((driver.speed - targetSpeed) / 45, 0, 1),
    steer: clamp(steer, -1, 1), automatic: true,
  };
}

export function advanceRace(race, track, state, input = {}, difficulty = "normal", dt = RACE_STEP) {
  const elapsed = state.elapsed + dt;
  if (elapsed < 0) return { ...state, elapsed };
  const drivers = state.drivers.map((driver, i) => {
    if (driver.finish !== null) return driver;
    const control = i === 0 ? input : routeInput(race, track, driver, state.drivers, PACES[driver.profile], DIFFICULTY[difficulty]);
    return drive(race, track, driver, control, elapsed, dt);
  });
  for (let i = 0; i < drivers.length; i++) {
    for (let j = i + 1; j < drivers.length; j++) {
      const a = drivers[i], b = drivers[j];
      if (a.finish !== null || b.finish !== null) continue;
      const separation = wrap(a.progress - b.progress + track.length / 2, track.length) - track.length / 2;
      if (Math.abs(separation) >= 18 || Math.abs(a.lane - b.lane) >= 15) continue;
      const trailing = separation > 0 ? b : a;
      const leading = trailing === a ? b : a;
      const side = trailing.lane >= leading.lane ? 1 : -1;
      trailing.lateralSpeed += side * 15;
      leading.lateralSpeed -= side * 9;
      trailing.speed = Math.min(trailing.speed * .91, leading.speed + 5);
      a.contact = b.contact = true;
    }
  }
  return { elapsed, drivers };
}

export function raceStanding(state) {
  return [...state.drivers].sort((a, b) => {
    if (a.finish !== null && b.finish !== null) return a.finish - b.finish || b.progress - a.progress;
    if (a.finish !== null) return -1;
    if (b.finish !== null) return 1;
    return b.progress - a.progress;
  });
}

export function raceLap(driver, race, track) {
  return clamp(1 + Math.floor(driver.progress / track.length), 1, race.laps);
}

export function verifyRace(game) {
  const race = game.race;
  const track = prepareRace(race);
  if (track.length < 800 || track.length > 3400) throw new Error("The circuit length exceeds the browser racing budget.");
  const trackSamples = track.edges.filter((_, i) => i % 3 === 0);
  for (const [i, a] of trackSamples.entries()) {
    for (const b of trackSamples.slice(i + 1)) {
      const distance = Math.abs(a.start - b.start);
      if (Math.min(distance, track.length - distance) > race.width * 2.1 && Math.hypot(a.x - b.x, a.y - b.y) < race.width * .82) {
        throw new Error("Non-adjacent sections of the circuit overlap.");
      }
    }
  }
  let drill = { ...startRace(race), elapsed: 0 };
  for (let i = 0; i < 100; i++) drill = advanceRace(race, track, drill, { throttle: 1, automatic: false }, game.difficulty);
  const accelerated = drill.drivers[0];
  const shifted = advanceRace(race, track, drill, { throttle: 1, automatic: false, shift: 1 }, game.difficulty).drivers[0];
  const braking = advanceRace(race, track, drill, { brake: 1 }, game.difficulty).drivers[0];
  const steering = advanceRace(race, track, drill, { steer: 1 }).drivers[0];
  const drifting = advanceRace(race, track, drill, { drift: true, steer: 1 }).drivers[0];
  if (accelerated.speed < 59 || shifted.gear !== 2 || braking.speed >= accelerated.speed ||
      steering.lateralSpeed <= accelerated.lateralSpeed || !drifting.drift) {
    throw new Error("The throttle, brake, steering, drifting or manual gearing check failed.");
  }

  let winnerTime = 0, overtakes = 0;
  for (const [car] of race.garage.entries()) {
    let state = startRace(race, car), previous = raceStanding(state).map((driver) => driver.id).join("/");
    for (let tick = 0; tick < 60 * 340; tick++) {
      const input = routeInput(race, track, state.drivers[0], state.drivers, [1.03, 0], 1, true);
      state = advanceRace(race, track, state, input, game.difficulty);
      const order = raceStanding(state).map((driver) => driver.id).join("/");
      if (order !== previous) overtakes++;
      previous = order;
      if (state.drivers.every((driver) => driver.finish !== null)) break;
    }
    const player = state.drivers[0];
    if (state.drivers.some((driver) => driver.finish === null || driver.lapTimes.length !== race.laps)) {
      throw new Error("A garage vehicle or its AI rivals could not finish all laps.");
    }
    if (car === 0) winnerTime = Math.round(player.finish * 10) / 10;
  }
  if (!overtakes || startRace(race).drivers[0].finish !== null) throw new Error("Standings did not respond to overtaking or restart.");
  return { laps: race.laps, cars: race.garage.length, rivals: race.rivals.length, overtakes, finish_seconds: winnerTime };
}
