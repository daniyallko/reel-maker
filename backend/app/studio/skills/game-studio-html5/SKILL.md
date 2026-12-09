---
name: game-studio-html5
description: Engineer, playtest, inspect screenshots, and polish a standalone HTML5 browser game inside the workspace.
---

Build inside `src/` using clean modular code and ensure `dist/index.html` (or `src/index.html`) runs cleanly at 1280x720 and responsive sizes.
1. Use fixed 60Hz gameplay updates (`window.ArcadeKit` from `../kit/runtime-kit.js`), crisp high-DPI canvas or WebGL2/Three.js (`../vendor/three.min.js` when needed via classic `<script src>`), procedural lighting/gradients/shadows, animated silhouettes, hit-stop, particles, screenshake, telegraphing before enemy attacks, and Web Audio music + SFX unlocked on first input.
2. NEVER call raw `localStorage` or external HTTP/CDN URLs directly (`ArcadeKit.safeStorage()` handles persistence safely inside `<iframe sandbox="allow-scripts">`).
3. Render an atmospheric Title screen with an unmistakable clickable Start button plus Space/Enter trigger, persistent HUD with clear contrast, Mute (`STUDIO_MUTE` listener), Pause, and Restart (`R` or button), and register `window.__GAME_QA__ = { snapshot: () => ({ phase, score, health, player, entities }) }`.
4. Use classic `<script src="./...">` files inside `src/` (avoid unbundled ES `import` statements) and run the provided Python Playwright smoke script (`qa/smoke_test.py`) against `src/index.html`, inspect captured screenshots (`qa-title.png`, `qa-active.png`) via `read_file` to judge visual craft and layout yourself, fix any flaws, and save cleanly.
5. Keep per-frame rendering fast under both hardware GPUs and software browsers: pre-bake complex radial glows or textures to small offscreen canvases during init instead of calling `shadowBlur` or reallocating hundreds of `createRadialGradient()` objects every frame.
