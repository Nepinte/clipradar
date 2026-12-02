# ClipRadar — live alerts + auto clipping

Tracks streamers on **Twitch, Kick and YouTube**. When one goes live you get a **Gmail alert**, and a
GitHub Action records the stream and **auto-cuts the best moments** into ready-to-post clips.

- Dashboard: GitHub Pages (`docs/index.html`)
- Live checks: GitHub Actions every ~5 min (`watch.yml`)
- Clipping: GitHub Actions (`clip.yml`), clips saved in **Releases** and shown on the dashboard

## How the clipping works
1. Records the stream in 10-minute chunks while it's still live (up to 4 h, configurable)
2. Scores every second: **audio excitement** (screams, laughs, sudden loud moments) + **Twitch chat spikes**
   (message bursts and hype words like KEKW, W, "clip it", 💀)
3. Cuts the top moments (20 s before the peak, 10 s after)
4. Makes a **16:9 clip** and a **9:16 vertical clip** (blurred background) with **TikTok-style word-by-word captions**
5. Uploads them as soon as they're ready and emails you when the stream ends

## Setup (10 minutes)
1. **Create a public GitHub repo** and upload every file in this folder (keep the `.github` folder).
2. **Gmail app password**: turn on 2-Step Verification on your Google account, then make an app password at
   https://myaccount.google.com/apppasswords
3. In the repo: **Settings → Secrets and variables → Actions → New repository secret**
   - `GMAIL_ADDRESS` — your Gmail address
   - `GMAIL_APP_PASSWORD` — the 16-letter app password
   - `NOTIFY_TO` — *(optional)* send alerts to a different email
   - `YTDLP_COOKIES` — *(optional)* paste a cookies.txt export if YouTube blocks the checks
4. **Settings → Actions → General → Workflow permissions** → choose **Read and write permissions** → Save.
5. **Settings → Pages** → Source: *Deploy from a branch* → Branch `main`, folder `/docs` → Save.
6. Edit **`streamers.json`** with the people you clip (`auto_clip: false` = alerts only).
7. **Actions tab** → enable workflows → open **Watch streamers** → **Run workflow** once.

Your dashboard is at `https://<your-username>.github.io/<repo-name>/`.

## Tweak it (`config.json`)
| Setting | What it does |
|---|---|
| `max_record_minutes` | how long to record each stream (max 330, GitHub's 6 h job limit) |
| `max_clips_per_chunk` | best moments per 10 min |
| `sensitivity` | higher = fewer, only big moments (try 2–4) |
| `seconds_before_peak` / `seconds_after_peak` | clip length around the moment |
| `chat_hype_words` | words in Twitch chat that count as hype |
| `make_vertical`, `vertical_zoom`, `captions` | the TikTok/Shorts version |

To clip someone manually: **Actions → Auto clip stream → Run workflow** and paste their URL.

## Good to know
- GitHub's schedule sometimes runs late, so alerts can arrive 5–15 min after they go live.
- YouTube often blocks GitHub's servers. If YouTube streamers show ⚠ errors, add the `YTDLP_COOKIES` secret.
- Chat-based scoring is Twitch only; Kick and YouTube use the audio scoring.
- Public repo = your clips are public too. Follow each streamer's clipping rules.
