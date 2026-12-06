import { pointOnRace, type PreparedRace, type RaceState } from "../../backend/app/original_games/racing_runtime.mjs";
import type { AssetRole, RaceSpec } from "./original-game";

const SCENE = 1100;
export const RACE_WIDTH = 960;
export const RACE_HEIGHT = 486;
export type RaceImages = Map<AssetRole, HTMLImageElement>;

function trackPath(track: PreparedRace) {
  const path = new Path2D();
  track.edges.forEach((point, i) => { if (i === 0) path.moveTo(point.x, point.y); else path.lineTo(point.x, point.y); });
  path.closePath();
  return path;
}

function surfacePatch(ctx: CanvasRenderingContext2D, track: PreparedRace, race: RaceSpec, index: number) {
  const edge = track.edges[index], next = track.edges[(index + 1) % track.edges.length];
  if (edge.surface === "asphalt") return;
  ctx.lineWidth = race.width - 5;
  ctx.strokeStyle = edge.surface === "wet" ? "#486b8baa" : "#80654dad";
  ctx.beginPath();
  ctx.moveTo(edge.x, edge.y);
  ctx.lineTo(next.x, next.y);
  ctx.stroke();
}

export function drawRaceScene(race: RaceSpec, track: PreparedRace, images: RaceImages) {
  const scene = document.createElement("canvas");
  scene.width = scene.height = SCENE;
  const ctx = scene.getContext("2d");
  if (!ctx) throw new Error("This browser could not open the racing canvas.");
  ctx.drawImage(images.get("scenery")!, 0, 0, SCENE, SCENE);
  ctx.translate(SCENE / 2, SCENE / 2);
  const path = trackPath(track);
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.strokeStyle = "#182524a0";
  ctx.lineWidth = race.width + 35;
  ctx.stroke(path);
  ctx.strokeStyle = race.shoulder;
  ctx.lineWidth = race.width + 22;
  ctx.stroke(path);
  ctx.strokeStyle = race.road;
  ctx.lineWidth = race.width;
  ctx.stroke(path);
  const texture = ctx.createPattern(images.get("tile")!, "repeat");
  if (texture) {
    ctx.strokeStyle = texture;
    ctx.globalAlpha = .7;
    ctx.stroke(path);
    ctx.globalAlpha = 1;
  }
  for (let i = 0; i < track.edges.length; i++) surfacePatch(ctx, track, race, i);
  ctx.strokeStyle = "#ece4cfab";
  ctx.setLineDash([17, 18]);
  ctx.lineWidth = 2;
  ctx.stroke(path);
  ctx.setLineDash([]);
  ctx.strokeStyle = "#fff1c4c8";
  ctx.lineWidth = 1.4;
  for (const sign of [-1, 1]) {
    ctx.beginPath();
    track.edges.forEach((edge, i) => {
      const lane = sign * (race.width / 2 - 4);
      const x = edge.x - edge.dy * lane, y = edge.y + edge.dx * lane;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.closePath();
    ctx.stroke();
  }
  const start = track.edges[0];
  ctx.save();
  ctx.translate(start.x, start.y);
  ctx.rotate(start.angle + Math.PI / 2);
  const square = race.width / 10;
  for (let row = 0; row < 2; row++) {
    for (let column = 0; column < 10; column++) {
      ctx.fillStyle = (column + row) % 2 ? "#edf3e9" : "#17212a";
      ctx.fillRect(-race.width / 2 + square * column, row * 7 - 7, square, 7);
    }
  }
  ctx.restore();

  track.edges.forEach((edge, i) => {
    if (i > 0 && track.edges[i - 1].sector === edge.sector) return;
    const x = edge.x + edge.dy * (race.width / 2 + 25);
    const y = edge.y - edge.dx * (race.width / 2 + 25);
    ctx.font = "600 12px system-ui";
    ctx.textAlign = "center";
    const label = race.sectors[edge.sector].name;
    const width = ctx.measureText(label).width + 15;
    ctx.fillStyle = "#101a26df";
    ctx.fillRect(x - width / 2, y - 15, width, 20);
    ctx.fillStyle = "#edf3e9";
    ctx.fillText(label, x, y);
  });
  return scene;
}

export function drawRaceFrame(ctx: CanvasRenderingContext2D, race: RaceSpec, track: PreparedRace, state: RaceState,
  scene: HTMLCanvasElement, images: RaceImages, accent: string) {
  const player = state.drivers[0];
  const view = pointOnRace(track, player.progress + 37, player.lane * .48);
  const scale = 1.07;
  ctx.fillStyle = race.ground;
  ctx.fillRect(0, 0, RACE_WIDTH, RACE_HEIGHT);
  ctx.save();
  ctx.translate(RACE_WIDTH / 2 - view.x * scale, RACE_HEIGHT / 2 - view.y * scale);
  ctx.scale(scale, scale);
  ctx.drawImage(scene, -SCENE / 2, -SCENE / 2);
  state.drivers.forEach((driver, index) => {
    const point = pointOnRace(track, driver.progress, driver.lane);
    ctx.save();
    ctx.translate(point.x, point.y);
    if (index === 0) {
      ctx.strokeStyle = accent;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(0, 0, 22, 0, Math.PI * 2);
      ctx.stroke();
    }
    const skid = Math.max(-.65, Math.min(.65, driver.lateralSpeed / Math.max(45, driver.speed)));
    ctx.rotate(point.angle + Math.PI / 2 + skid * (driver.drift ? 1.6 : .8));
    if (driver.drift) {
      ctx.fillStyle = "#e0ebee77";
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.ellipse(side * 6, 18, 5, 9, 0, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    const car = race.garage[driver.car];
    const image = images.get(car.asset)!;
    ctx.drawImage(image, -20, -26, 40, 52);
    ctx.restore();
    ctx.textAlign = "center";
    ctx.font = index === 0 ? "bold 12px system-ui" : "11px system-ui";
    ctx.strokeStyle = "#1b2533";
    ctx.lineWidth = 4;
    ctx.strokeText(driver.name, point.x, point.y - 28);
    ctx.fillStyle = index === 0 ? accent : "#e8ece0";
    ctx.fillText(driver.name, point.x, point.y - 28);
  });
  ctx.restore();

  ctx.save();
  const insetX = RACE_WIDTH - 89;
  ctx.fillStyle = "#121b27e8";
  ctx.fillRect(insetX - 67, 15, 134, 115);
  ctx.translate(insetX, 73);
  ctx.scale(.15, .15);
  ctx.lineWidth = 34;
  ctx.strokeStyle = "#758898";
  ctx.stroke(trackPath(track));
  state.drivers.forEach((driver, i) => {
    const point = pointOnRace(track, driver.progress);
    ctx.fillStyle = i === 0 ? accent : "#ecedef";
    ctx.beginPath();
    ctx.arc(point.x, point.y, i === 0 ? 22 : 14, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.restore();

  if (state.elapsed < 0) {
    ctx.fillStyle = "#121b27e8";
    ctx.fillRect(RACE_WIDTH / 2 - 38, RACE_HEIGHT / 2 - 97, 76, 60);
    ctx.fillStyle = accent;
    ctx.font = "700 36px system-ui";
    ctx.textAlign = "center";
    ctx.fillText(String(Math.ceil(-state.elapsed)), RACE_WIDTH / 2, RACE_HEIGHT / 2 - 55);
  }
}
