# Reel Maker project audit plan

1. Inventory the current workspace, read the existing plans, and trace the HTML-first reel and legacy trailer entry points across the browser, API, job state, AI providers, and local media tools.
2. Review input handling, attachment extraction, public research, Antigravity prompts and skills, claim verification, storyboard quality, motion, voice, soundtrack, and MP4 export. Trace what survives retries and editor changes.
3. Review the dashboard, timeline, project navigation, keyboard and mobile behavior, loading and failure states, browser playback, and edit persistence.
4. Review the production boundary between Cloudflare Pages and Oracle, including access controls, privacy, concurrency, storage, resource limits, health checks, and recovery.
5. Run the available automated checks and inspect one existing Antigravity reel, its artifacts, and the available stage timings. Record reproducible evidence and the limits of the sample.
6. Write a prioritized report with source links, specific changes, acceptance checks, and a rollout sequence. Include both pipelines and identify which improvements need production or user data to validate.
