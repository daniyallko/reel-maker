# Hosting Game Maker on Oracle and Cloudflare Pages

The Oracle VM runs FastAPI and the authenticated Antigravity CLI. Cloudflare Pages serves the editor and sends API, audio, and export requests through an authenticated Cloudflare Tunnel. The initial deployment is a shared private studio for trusted users.

## Prepare Oracle

Use Ubuntu 24.04+ on x86_64 or ARM64 (`aarch64`) with 4–8 GiB+ RAM and 40+ GB disk recommended for Chromium, FFmpeg, ONNX/`rembg`, and Piper TTS. Install Python 3.12+ (Python 3.14 works natively on Ubuntu 26.04), Node.js 22 system-wide (`/usr/bin/node` or `/usr/local/bin/node`, not an `nvm` shell install — the game worker needs `node` on the systemd `PATH`), Git, curl, FFmpeg, `fonts-liberation`, and `fonts-dejavu-core`. Set `ORIGINAL_GAME_DESIGN_TIMEOUT_SECONDS` if the default six-minute Antigravity game design deadline needs adjustment. Create a `gamemaker` system user with home `/var/lib/game-maker` (`useradd --system --home-dir /var/lib/game-maker --create-home --shell /usr/sbin/nologin gamemaker`, since `ProtectHome=true` hides `/home/*`) and a writable data directory at `/var/lib/game-maker/data`. Check out the repository at `/opt/game-maker`. From `/opt/game-maker/backend`, create the environment at `.venv` and install the backend with `pip install -e .` (or `pip install -c constraints-linux-py312.txt -e .` on Python 3.12). Install Playwright Chromium and OS dependencies and download Piper's `en_US-lessac-high` voice to `/var/lib/game-maker/data/localvoices`. Install Chromium's browser files as the service account so Uvicorn can find them. [Project runtime setup](../../README.md)

Follow Google's Linux CLI installation instructions as `gamemaker`. Verify `/var/lib/game-maker/.local/bin/agy --version` and `agy models` under that account. If using a private Google AI Pro plan, sign in from an SSH terminal as the same service user with Google's remote OAuth flow and verify usage from that account. Use the remote account's own cached credentials. [Official CLI installation](https://antigravity.google/docs/getting-started?tab=cli) · [Official CLI authentication](https://antigravity.google/docs/install?tab=cli)

Copy `backend.env.example` to `/etc/game-maker/backend.env` with restrictive permissions (`0640`, `root:gamemaker`). Set a random `REEL_ORIGIN_SECRET` for the Pages-to-FastAPI connection. Sign in to Antigravity as the service account and verify its `agy models` output includes `gemini-4-hydrogen-xhigh`. Ship the backend package and Pages build from their respective project directories. The provider archive is a repository reference.

Install `game-maker.service` and `game-maker-export.service` under `/etc/systemd/system/`. Both services load `/etc/game-maker/backend.env` so `CUTLINE_DATA_DIR` stays synchronized, and the API binds `127.0.0.1:8001`. With `STUDIO_EXPORT_WORKER=external`, the API records each export for the dedicated worker, which runs Chromium and FFmpeg without external network access.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now game-maker game-maker-export
curl --fail http://127.0.0.1:8001/api/health
```

Check that the response reports `antigravity`, then generate a strict reel and confirm that the Build log reports `gemini-4-hydrogen-xhigh` for planning and frame review. Repeat after reboot. Keep Uvicorn on loopback with one worker. Studio checkpoints, generation leases, and queued export requests survive restart. Keep the API and export worker pointed at the same SQLite state directory. Confirm that the Pages proxy streams Build log events before completion, reconnects after refresh, and that a pending download completes after restarting the export worker.

## Connect Pages and Oracle

Run `cloudflared` on the Oracle VM for your `game-maker` tunnel (either via dashboard token `--token-file /etc/cloudflared/token` or local config `cloudflared.config.example.yml`) and map your origin hostname to `http://127.0.0.1:8001`. Make a Cloudflare Access application for that origin hostname with a Service Auth policy and issue a service token. Create a separate Access application for the dashboard hostname and authorize the initial users. [Tunnel routing](https://developers.cloudflare.com/tunnel/concepts/routing/) · [Access service tokens](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/)

Deploy the frontend via Cloudflare Pages Git integration or directly from the CLI with Wrangler (`frontend/wrangler.toml`, project `game-maker`). For Git integration, set the root directory to `frontend`, build command to `npm run build -- --webpack`, and build output to `out`, with `NODE_VERSION=22` and `CLOUDFLARE_PAGES=1`. For CLI deployment from `frontend/`, run `npx wrangler login` once, build with `CLOUDFLARE_PAGES=1 npm run build -- --webpack`, and deploy with `npx wrangler pages deploy out`. Add the following bindings (dashboard Variables/Secrets or `npx wrangler pages secret put`) to the Pages application.

| Binding | Value |
| --- | --- |
| `BACKEND_ORIGIN` | The tunnel's HTTPS hostname, such as `https://game-origin.example.com` |
| `CF_ACCESS_TEAM_DOMAIN` | The dashboard Access team's HTTPS domain, such as `https://your-team.cloudflareaccess.com` |
| `CF_ACCESS_AUD` | The dashboard Access application's audience tag |
| `ORIGIN_ACCESS_CLIENT_ID` and `ORIGIN_ACCESS_CLIENT_SECRET` | The origin Service Auth token pair, stored as secrets |
| `REEL_ORIGIN_SECRET` | The random secret also configured on Oracle, stored as a secret |

Associate the dashboard custom domain with Pages. Protect preview deployments separately or leave their production origin credentials unset. The proxy checks the dashboard Access JWT and forwards requests only to the configured HTTPS origin. [Pages static Next.js build](https://developers.cloudflare.com/pages/framework-guides/nextjs/deploy-a-static-nextjs-site/) · [Access JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/)

Set the dashboard's `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` on Oracle as well when enabling per-project access. Check that all users sign in through the dashboard application. Existing data stays private until an operator assigns each project to the intended subject. Run the commands with the service environment and service account.

```bash
.venv/bin/python -m app.studio_admin assign-project PROJECT_ID ACCESS_SUBJECT
.venv/bin/python -m app.studio_admin assign-project LEGACY_PROJECT_ID ACCESS_SUBJECT --pipeline trailer
```

The service environment also controls request limits, generation concurrency, and startup recovery. Align upload sizes with the Pages and Tunnel limits tested in your staging environment.

## Backup and restore

Pause intake and let workers finish before taking a consistent metadata and media snapshot. Store the backup outside the live data directory in protected storage. Verify every file before copying the snapshot's `data` directory into a fresh staging data directory. Start the same app revision there and test project permissions, playback, and an interrupted job.

```bash
.venv/bin/python -m app.studio_admin backup /var/backups/game-maker/snapshot-YYYYMMDD
.venv/bin/python -m app.studio_admin verify-backup /var/backups/game-maker/snapshot-YYYYMMDD
.venv/bin/python -m app.studio_admin expire-stills --days 30
.venv/bin/python -m app.studio_admin cleanup
.venv/bin/python -m app.studio_admin timing-report
```

The thumbnail expiry command only reports candidates by default. Use its `--apply` option after reviewing the count. Thumbnail files are generated again as needed.

The backend sweeps disposable files on startup and every 15 minutes. Files become eligible 24 hours after their last write. The sweep covers timeline thumbnails, generated scores, waveform caches, intermediate frames from completed Studio reels, and abandoned export fragments. It retains source uploads, approved playback and downloads, resumable generation files, and active export inputs. Use `cleanup` for a dry run or `cleanup --apply` for an immediate sweep. Set `STUDIO_CLEANUP_ENABLED=false` in the backend environment to disable scheduled sweeps.

Check `/api/games/ready` for writable game storage and `/api/reels/ready` for the full media runtime. `/api/ready` remains the reel readiness endpoint for existing deployments. Include `games.sqlite3` in the data snapshot so game drafts, active share links, and queued revisions can be restored.

Run `python -m app.studio_admin timing-report` from the backend environment. It reports per-stage queue and execution timing, total and p95, cache hits, and failed attempts by category, plus export timings. Compare matched inputs when judging a release.

## Verify

- Open the dashboard, create a reel with an uploaded image, and watch live progress. Verify the job reports Antigravity.
- Refresh the editor and player, open an old shared reel URL, scrub with audio, and download an MP4.
- Restart Oracle during a test job and resume it after the service returns. Verify direct origin and unauthenticated API requests are denied.

For a public multi-user launch, add per-user project ownership and generation quotas before replacing the private Access policy. The current private deployment grants authorized studio users access to the same project store.
