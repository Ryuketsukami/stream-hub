# publish

Posts approved clips and keeps the state of every post.

Status: nothing is built in this folder yet. It needs the developer apps listed in `docs/accounts.md`.

## What is decided

- It reads `clips/<id>.json` beside each rendered clip in the session folder: title, description, tags, kind, duration.
- YouTube takes long videos and Shorts through `videos.insert`. A vertical video of at most 3 minutes becomes a Short by itself.
- Instagram takes Reels through its publishing interface. Instagram fetches the video from a public address, so the file is served for a few minutes from a machine that has one.
- TikTok gets the video as a draft in the phone app, and the streamer posts it with one tap. TikTok does not approve upload tools made for one's own account, and a scripted browser breaks its terms.
- For the first three streams nothing is posted without the streamer's yes. After that, approved-by-default.
- Every post has a state: waiting for approval, scheduled, posted, failed.
