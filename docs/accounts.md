# Accounts and keys

Everything the system needs from the outside, in the order it is needed. Each value goes into `data/secrets.env` under the name shown, or into `data/tokens/` as a file. Nothing here ever goes into git.

Only the channel owner can create these. An agent cannot.

## 1. To go live: stream keys

Needed for the first real stream. Each platform shows the key on its own settings page. Once the developer apps of section 2 exist, the keys can be read through them instead (Twitch scope `channel:read:stream_key`, Kick `streamkey:read`, YouTube `liveStreams` with the stream's ingestion info), so copying them by hand is only needed to go live before the apps exist.

| Platform | What to copy | Where it is | Name in `secrets.env` |
|---|---|---|---|
| Twitch | Primary stream key | Creator Dashboard, Settings, Stream | `TWITCH_STREAM_KEY` |
| Kick | Stream URL and stream key | Creator Dashboard, Settings, Stream | `KICK_STREAM_URL`, `KICK_STREAM_KEY` |
| YouTube | Stream key | YouTube Studio, Go live, Stream | `YOUTUBE_STREAM_KEY` |

YouTube asks a new channel to enable live streaming first, and that can take up to 24 hours. Do it before the day of the first stream.

Check with `uv run hub live targets`. It reports each platform as configured or not, and never shows a key.

## 2. To set titles, read chat and receive donations: one developer app per platform

Needed for the parts that are not built yet: setting the title and category from one command, saving chat, and turning real donations into alerts. Create them when convenient; nothing breaks without them.

Where an app asks for a redirect address, enter `http://localhost:8790/callback`.

| Platform | What to create | Where | What to copy |
|---|---|---|---|
| Twitch | An application. The account needs two-factor sign-in first. | <https://dev.twitch.tv/console> | Client ID and client secret: `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` |
| Kick | A developer app. The account needs two-factor sign-in first. | Account settings, Developer. Guide: <https://docs.kick.com/getting-started/kick-apps-setup> | Client ID and client secret: `KICK_CLIENT_ID`, `KICK_CLIENT_SECRET` |
| YouTube | A Google Cloud project with "YouTube Data API v3" switched on, a sign-in consent screen, and a sign-in client of type "Desktop app" | <https://console.cloud.google.com/> | The client's JSON file, saved as `data/tokens/google-client.json` |

Two notes on the Google project. Publish the consent screen ("In production") instead of leaving it in "Testing", because a testing app loses its login every 7 days. The same project also covers uploads in section 3.

Kick delivers chat and donations by calling a public address. That needs a small forwarder on a machine with a public name. It is designed when that part is built.

## 3. To post clips

Needed for `publish/`, which is not built yet.

| Platform | What to create | Where | What to copy |
|---|---|---|---|
| YouTube | Nothing new. The Google project from section 2 covers uploads. | | |
| Instagram | Switch the Instagram account to a professional account (Creator or Business). Then a Meta developer app with the Instagram product, with that Instagram account added as a tester. | Instagram app settings; <https://developers.facebook.com/apps> | App ID and app secret: `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET` |
| TikTok | Hold off. TikTok limits what an unreviewed app may do, and its review rejects tools that post only to their maker's account. What a draft upload needs is confirmed before this is asked of you. | <https://developers.tiktok.com/> | |

Instagram fetches each video from a public address. A machine with a public name serves the file for the few minutes that takes.
