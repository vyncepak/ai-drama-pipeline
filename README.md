# AI Drama Pipeline

Automated short-form and long-form drama video generation, trend scouting,
multi-platform publishing (YouTube + TikTok), and self-optimizing analytics —
hosted 100% for free on GitHub Actions + GitHub Pages.

## Quick start

1. **Fork or create** the repository `vyncepak/ai-drama-pipeline` (public — free Actions minutes).
2. **Copy all files** from this package into the matching paths.
3. **Add repository secrets** (Settings → Secrets and variables → Actions):
   - `GEMINI_API_KEY` — Google AI Studio key
   - `PIXABAY_API_KEY` — pixabay.com/api/docs
   - `YOUTUBE_CLIENT_SECRET_JSON` — full `client_secret.json` content as one line
   - `YOUTUBE_REFRESH_TOKEN` — obtained via Google OAuth Playground or `gcloud`
   - `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN` — from TikTok Developer portal
   - `POLLINATIONS_API_KEY` (optional) — higher rate limits for image gen
4. **Enable GitHub Pages** (Settings → Pages → Branch: `main` → `/docs`).
5. **Open the dashboard** at `https://<your-username>.github.io/ai-drama-pipeline/`.
6. **Enter your GitHub PAT** in the Settings modal (fine-grained, `contents:write` + `actions:write` on this repo only).
7. **Choose Manual mode** first, click **Generate Ideas**, review and approve.

## Architecture

- **`.github/workflows/worker.yml`** — hourly cron + manual `workflow_dispatch`. Reads `data/config.json`, runs the pipeline, commits state JSON back to the repo.
- **`.github/workflows/analytics.yml`** — every 6h, fetches YouTube/TikTok metrics, updates `docs/stats.json`, recalculates the Epsilon-Greedy bandit hours.
- **`src/trend_scout.py`** — pulls Google Trends RSS + Reddit rising posts, calls Gemini for original drama ideas with concrete 3-line scripts.
- **`src/uniqueness_guard.py`** — 4-layer anti-repetition (premise Jaccard, Pixabay video IDs, Pixabay audio IDs, Pollinations hashes + voice/caption style combos).
- **`src/video_builder.py`** — edge-tts voice + Pollinations images (Ken Burns) + Pixabay B-roll + ASS burned captions. Renders to `/tmp`, deletes after upload.
- **`src/uploader.py`** — YouTube Data API v3 (with `containsSyntheticMedia=True`) + TikTok `video.upload` (Inbox draft, manual Publish step).
- **`src/optimizer.py`** — Epsilon-Greedy bandit, 80% exploit top-3 hours / 20% explore.
- **`docs/index.html`** — single-file Tailwind + Chart.js dashboard.

## Important constraints

- **TikTok**: `video.upload` scope sends the video to your TikTok inbox as a draft. You must open TikTok and tap **Post** to publish. `video.publish` requires TikTok's explicit approval (2–6 weeks).
- **Pollinations**: the free `image.pollinations.ai` endpoint is rate-limited (~1 image per 45s per IP) and caps output around 768×768. Set `POLLINATIONS_API_KEY` for higher limits.
- **Pixabay**: has **no music API**. `video_builder.py` calls `pixabay.com/api/` with `category=music` — if your key doesn't return audio results, the pipeline falls back to voice-only. Add static CC0 tracks under `assets/music/` and extend `_pixabay_music()` if you need background music.
- **YouTube quota**: 10,000 units/day. Each `videos.insert` costs ~100 units, so 5/day (500 units) is safe with plenty of headroom for the analytics reads.

## License

MIT