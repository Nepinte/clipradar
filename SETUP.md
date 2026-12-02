# ClipRadar setup guide

Do the sections in order. Every key or password goes into GitHub here:
**https://github.com/Nepinte/clipradar/settings/secrets/actions → New repository secret**

| Secret | Used for |
|---|---|
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | Email alerts |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | Private storage for clips and status |
| `ANTHROPIC_API_KEY` | Claude picks the moments and writes titles |
| `UPLOADPOST_API_KEY`, `UPLOADPOST_USER` | Posting to YouTube Shorts |
| `YOUTUBE_API_KEY` | Finding videos trending in the USA |
| `SITE_KEY` | Your encryption key for the lock screen |

---

## Lock screen (your encryption key)
Your site opens on a lock screen. Only your key gets in.
1. Make up a key, at least 8 characters. Something long is best, like `purple-tiger-river-2049`. Don't share it, and don't paste it in chats.
2. Add it as the GitHub secret `SITE_KEY`.
3. Open **Actions → Set site key → Run workflow**. This saves a scrambled fingerprint of the key (never the key itself) so the lock screen can check it.
4. Open your site and enter the key. The device stays unlocked for 30 days. The **🔒 Lock** button at the top locks it again.

To change the key, update the secret and run **Set site key** again.

**On Cloudflare** (see Private website below), also add `SITE_KEY` in your Pages project: **Settings → Variables and Secrets → Add → Type: Secret**. Then the key is checked on the server, and nothing (no page, no clip) loads without it. On GitHub Pages the lock screen is only a front door, because GitHub's files are public.

---

## Email alerts
1. Turn on 2-Step Verification on your Google account.
2. Make an app password at https://myaccount.google.com/apppasswords
3. Add the secrets `GMAIL_ADDRESS` (your Gmail) and `GMAIL_APP_PASSWORD` (the 16 letters).

---

## Private website
This moves your bot screen and clips to Cloudflare, where only you can open them. Cloudflare's free plan covers it.

### 1. Make a storage bucket for clips
1. Sign up at https://dash.cloudflare.com
2. In the left menu open **R2 Object Storage** and click **Create bucket**. Name it `clipradar`.
3. On the R2 overview page, copy your **Account ID**. That's the secret `R2_ACCOUNT_ID`.
4. Click **Manage API tokens → Create API token**. Permission: **Object Read & Write**, only for the `clipradar` bucket.
   Copy the **Access Key ID** into `R2_ACCESS_KEY_ID` and the **Secret Access Key** into `R2_SECRET_ACCESS_KEY`.
5. Add the secret `R2_BUCKET` with the value `clipradar`.

### 2. Put the website on Cloudflare
1. In Cloudflare open **Workers & Pages → Create → Pages → Connect to Git**, and pick the `Nepinte/clipradar` repo.
2. Build settings: Framework **None**, build command **empty**, build output directory **`docs`**. Click **Save and Deploy**.
3. Open the new project → **Settings → Bindings → Add → R2 bucket**. Variable name **`BUCKET`**, bucket **clipradar**. Save, then go to **Deployments** and click **Retry deployment** on the latest one.
4. Your site is now at something like `https://clipradar.pages.dev`.

### 3. Lock it so only you can open it
1. In Cloudflare open **Zero Trust**. The first time, pick a team name and the **Free** plan.
2. Go to **Access → Applications → Add an application → Self-hosted**.
3. Application domain: your Pages address (for example `clipradar.pages.dev`). Add a second one with `*.clipradar.pages.dev` so preview links are locked too.
4. Add a policy: Action **Allow**, Include **Emails**, enter your Gmail address. Save.
5. Open your site. It now asks for your email and sends a code to your Gmail. Nobody else gets in.

### 4. Finish
1. In GitHub open **Settings → Secrets and variables → Actions → Variables** and add a variable `DASHBOARD_URL` set to your Cloudflare address. Emails will link there.
2. Turn off the old public site: **Settings → Pages → Source → None** (or unpublish).

Note: the bot's code stays in a public GitHub repo, because public repos get unlimited free bot time. Your clips, views and the website are private.

---

## Claude AI
1. Make an account at https://console.anthropic.com, add a little credit, and create an API key.
2. Add it as the secret `ANTHROPIC_API_KEY`.

For each loud or chat-spike moment, Claude reads the transcript and the chat messages, rates it 0–10, and drops anything under `ai.min_score` in `config.json` (default 6.5). For the ones it keeps, it writes the Shorts title, description and hashtags. The cost is usually a few cents per stream.

---

## YouTube posting
1. Sign up at https://app.upload-post.com. The free plan has 10 uploads a month, enough to test. Basic ($24/month) has unlimited uploads.
2. Create a profile (for example `clipradar`) and **connect your YouTube channel** to it.
3. Create an API key.
4. Add the secrets `UPLOADPOST_API_KEY` (the key) and `UPLOADPOST_USER` (the profile name, for example `clipradar`).

Once those are in, the **Post to YouTube + learn** workflow runs every hour:
- **Learn:** it pulls views, likes and comments for every Short already posted.
- **Pick:** it ranks the new clips by Claude's score, plus what has worked before (kind of clip, streamer).
- **Schedule:** it posts the best ones at your best hours. Defaults are 12pm, 3pm, 6pm, 8pm and 10pm New York time, max 5 a day per channel, at least 2 hours apart. About 1 day in 3 it swaps one hour for a new one to test.
- **Adjust:** as views come in, it moves posting to the hours and kinds of clips that get the most views.

Change the limits in `config.json` → `posting`. To stop posting a streamer, set `"post": false` for them in `streamers.json`.

**Important:** only auto-post streamers who allow clipping, such as people running clipping programs or who gave you permission. Reposting someone's stream without permission can get your channel copyright strikes.

---

## Who to clip (streamers.json)
Each line is one creator. The options:

```json
{ "name": "xQc",     "url": "https://www.twitch.tv/xqc",          "auto_clip": true, "post": true },
{ "name": "MrBeast", "url": "https://www.youtube.com/@MrBeast",   "live": false, "videos": true, "post": true }
```
- `auto_clip`: record and clip when they go **live**
- `videos`: also clip their **new uploaded videos** (YouTube channels only)
- `live: false`: skip live checks (for channels that only upload videos)
- `post`: auto-post their clips to your YouTube Shorts

---

## YouTube videos + US trending
The bot checks every hour:
- **Channels you follow** (`"videos": true`): their newest uploads. The ones getting views fastest go first.
- **US trending (every 3 hours):** it checks YouTube's official trending list for the US and clips the **most-viewed** video it hasn't clipped yet (1 per check, max 8 a day). Change it in `config.json` → `videos.trending` (`every_hours`, `per_run`, `rank_by`: `views` or `speed`, `categories`: e.g. `["20"]` gaming, `["23"]` comedy, `["24"]` entertainment, `[]` = all).

It downloads the video, finds the best parts using YouTube's **most replayed** graph plus loud moments, and Claude picks the best ones and writes the title, description and hashtags.

**To turn on US trending:**
1. Go to https://console.cloud.google.com, create a project, then **APIs & Services → Library → YouTube Data API v3 → Enable**.
2. **APIs & Services → Credentials → Create credentials → API key**. Copy it.
3. Add it as the secret `YOUTUBE_API_KEY`.

**Trending clips wait for your OK.** They come from creators you didn't pick, so they show up on the bot screen with **Approve & post** and **Skip** buttons. Clips from creators in your own list post automatically if they have `"post": true`.

Limits are in `config.json` → `videos`: up to 4 videos a day from your channels, up to 8 from trending, and 3 clips per video.

**Warning:** reposting other people's uploaded videos is the fastest way to get copyright strikes or have your channel removed for "reused content". Only approve clips from creators who allow it (for example through a clipping program), and favor moments where your title or captions add something.

---

## Multiple channels
You can post to several YouTube channels, each with its own topic. They're set in `config.json` → `channels`:

| Channel | What it posts | Where clips come from | Posting |
|---|---|---|---|
| Streamer Clips | funny and hype streamer moments | your live streamers + their uploads | automatic |
| US Trending | the best moment of what's trending | US trending (every 3 h) | you approve each |
| Daily Inspiration | motivation, discipline, mindset | creators you pick + topic searches | automatic |
| Wealth Mindset | money, business, success advice | creators you pick + topic searches | automatic |
| Podcast Clips | best podcast moments | creators you pick + topic searches | automatic |
| Comedy Clips | funny moments, comedians | creators you pick + topic searches | automatic |
| Sports & Gaming | plays, highlights, reactions | creators you pick + topic searches | automatic |

**Talk mode:** for talking channels (inspiring, wealth, podcasts), the bot writes out the whole video and Claude reads it to find the best self-contained 20–59 second moments, instead of looking for loud moments.

**Connect a channel:**
1. Make the YouTube channel.
2. In Upload-Post, create **one profile per channel** (for example `wealth`) and connect that YouTube channel to it. Basic ($24) includes 5 profiles; Professional ($50) includes 25.
3. Put the profile name in `config.json` → that channel → `"uploadpost_user": "wealth"`, or just tell Claude the names.

A channel without a profile still makes clips. They just wait on the site until it's connected.

**Send a creator to a channel:** in `streamers.json`, add `"channel": "wealth"` (or `inspiring`, `podcasts`, ...) to their line, with `"videos": true` for YouTube creators.

**Change a channel:** edit its `about` (what Claude looks for), `sources.search` (search topics), `max_per_day`, `min_score` (how picky Claude is) and `approve` (`auto` or `manual`).

Each channel learns separately: its own best hours and days, its best kinds of clips, and which titles work. You can see this on **Results**, where there's a tab for each channel.
