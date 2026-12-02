# ClipRadar setup guide

Do the sections in order. Every key or password goes into GitHub here:
**https://github.com/Nepinte/clipradar/settings/secrets/actions → New repository secret**

| Secret | Used for |
|---|---|
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | Email alerts |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | Private storage for clips and status |
| `ANTHROPIC_API_KEY` | Claude picks the moments and writes titles |
| `UPLOADPOST_API_KEY`, `UPLOADPOST_USER` | Posting to YouTube Shorts |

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
- **Schedule:** it posts the best ones at your best hours. Defaults are 12pm, 3pm, 6pm and 9pm New York time, max 3 a day, at least 2 hours apart. About 1 day in 5 it also tests a new hour.
- **Adjust:** as views come in, it moves posting to the hours and kinds of clips that get the most views.

Change the limits in `config.json` → `posting`. To stop posting a streamer, set `"post": false` for them in `streamers.json`.

**Important:** only auto-post streamers who allow clipping, such as people running clipping programs or who gave you permission. Reposting someone's stream without permission can get your channel copyright strikes.
