import { verifyGame } from "./runtime.mjs";
import { verifyRace } from "./racing_runtime.mjs";
import { verifyScenario } from "./scenario_runtime.mjs";

let input = "";
for await (const chunk of process.stdin) input += chunk;
try {
  const game = JSON.parse(input);
  console.log(JSON.stringify(game.race ? verifyRace(game) : game.scenario ? verifyScenario(game.scenario) : verifyGame(game)));
} catch (error) {
  console.log(JSON.stringify({ error: error instanceof Error ? error.message : "Simulation failed." }));
  process.exitCode = 1;
}
