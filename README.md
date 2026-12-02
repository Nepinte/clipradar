# ClipRadar

An auto clipping bot for Twitch, Kick and YouTube streamers.

1. **Watch:** checks your streamers every 5 minutes, and YouTube channels + US trending every hour.
2. **Alert:** emails your Gmail when one goes live.
3. **Record:** records the stream (up to 4 h).
4. **Pick:** scores every second by loud reactions and Twitch chat hype, then **Claude** reads what was said and what chat typed, rates each moment 0–10 and drops the boring ones.
5. **Clip:** cuts a 9:16 Short with word-by-word captions, plus a 16:9 version.
6. **Post:** schedules the best clips to **YouTube Shorts** with Claude's title, description and hashtags.
7. **Learn:** reads the views on every Short and shifts posting to the hours and kinds of clips that work.

**Setup:** see [SETUP.md](SETUP.md).

| File | What it is |
|---|---|
| `streamers.json` | who to track (`auto_clip`, `post` per streamer) |
| `config.json` | clip length, AI strictness, posts per day, posting hours |
| `docs/` | the website (home page + bot screen) |
| `functions/` | private API for the website on Cloudflare |
| `scripts/` | the bot: `check_live`, `clipper`, `ai`, `publish`, `learn`, `store` |
| `.github/workflows/` | when each part runs |
