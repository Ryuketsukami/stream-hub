# References

Researched on 2026-12-12. Repositories to read or reuse, and the platform rules the design depends on. An entry marked "not confirmed" came from a secondary source or could not be opened, and has to be checked before the design relies on it.

## Avatar

| Project | Licence | Use for us |
|---|---|---|
| [Keshin2D-Unlimited](https://github.com/sa2kiryo/Keshin2D-Unlimited) | MIT | The engine we use. One picture in, layered model out, MediaPipe face tracking, OBS page address. Young: first commit 2026-11-25, one maintainer. |
| [Keshin2D](https://github.com/rotejin/Keshin2D) | MIT | The project it grew from. |
| [Mesh Avatar Studio](https://github.com/shinshin86/mesh-avatar-studio) | MIT | Same idea, OBS browser source documented as working. Best with head-and-shoulders art. First fallback. |
| [See-through](https://github.com/shitagaki-lab/see-through) | Apache-2.0 code, weights licence not stated | Splits one anime picture into up to 23 painted layers on a local graphics card. Does not rig. |
| [Anime2.5DRig](https://github.com/852wa/Anime2.5DRig) | MIT | Rigs a layered file and tracks with MediaPipe, with a transparent OBS mode. Ten commits. |
| [StretchyStudio](https://github.com/MangoLion/stretchystudio) | MIT | Rigs See-through output and exports Spine files. No tracking. |
| [EasyVtuber](https://github.com/yuyuyzl/EasyVtuber) | MIT | No rig at all: a neural model moves a 512x512 picture. Upper body only, visible artefacts. |
| [PNGTuber Plus](https://github.com/kaiakairos/PNGTuber-Plus) | Unlicense | The tool that uses sprite sheets as they are: frames that switch on speech and blinking. |
| [Inochi2D](https://github.com/Inochi2D/inochi2d) | BSD-2-Clause | Open rig format. Its editor has not had a release since 2024 and it has no automatic rigging. |
| [OpenSeeFace](https://github.com/emilianavt/OpenSeeFace) | BSD-2-Clause | Face tracking on the processor only, if MediaPipe ever falls short. |

Live2D Cubism: the editor is paid, the file format is closed, and every model starts from a picture someone separated into layers by hand and then rigged by hand. Its automatic helpers need that layered file first. It does not fit a build that has to be repeatable by script. Prices and licence terms: <https://www.live2d.com/en/sdk/license/>.

## Live

Platform rules:

- Twitch allows streaming to other platforms at the same time unless you signed an exclusivity agreement. The Twitch picture may not be worse than the others, and you may not send viewers away from Twitch. Not confirmed from Twitch's own page.
- Kick allows it. Members of its Partner Program must switch multistreaming on and are paid at a reduced rate while it is on. Its Clipping Program requires streaming only on Kick. <https://help.kick.com/en/articles/11091744-multistreaming-on-the-kick-partner-program>
- YouTube documents streaming across platforms itself. <https://support.google.com/youtube/answer/16404722>
- Showing other platforms' chat on a Twitch stream is still against Twitch's written rule. Not confirmed whether it is enforced.

What each platform takes in:

| Platform | Limit that matters |
|---|---|
| Kick | H.264 only, at most 1920x1080 at 60 frames, 1,000 to 8,000 kbps. <https://help.kick.com/en/articles/7066931-how-to-stream-on-kick-com> |
| Twitch | H.264 at about 6,000 kbps for most channels. Higher resolutions need its Enhanced Broadcasting, which does not go through a relay. Not confirmed. |
| YouTube | H.264, HEVC or AV1, up to 4K. <https://support.google.com/youtube/answer/2853702> |

One stream sent to all three is therefore capped by Kick: 1080p at 60 frames, H.264, about 6,000 kbps.

| Project | Licence | Use for us |
|---|---|---|
| [MediaMTX](https://github.com/bluenviron/mediamtx) | MIT | The relay. Takes one stream in and forwards it to several RTMP addresses. How it behaves when one platform drops is not documented and has to be tested. |
| [obs-multi-rtmp](https://github.com/sorayuki/obs-multi-rtmp) | GPL-2.0 | Fallback without a relay: OBS sends three streams itself. The PC then uploads three times. Has a build for OBS 32.1.2. |
| [Aitum Multistream](https://github.com/Aitum/obs-aitum-multistream) and [Aitum Vertical](https://github.com/Aitum/obs-vertical-canvas) | GPL-2.0 | A second vertical canvas in OBS, if a vertical live stream is ever wanted. |
| [Source Record](https://obsproject.com/forum/resources/source-record.1285/) | GPL-2.0 | Records single sources to their own files. Reviews report crashes, so it has to be tested before we depend on it. |
| [obsws-python](https://github.com/aatikturk/obsws-python) | GPL-3.0 | Python client for OBS's remote control: scenes, start and stop, recording, chapter markers. |
| [streamctl](https://github.com/xaionaro-go/streamctl) | CC0-1.0 | The closest existing "one control for OBS, YouTube, Twitch and Kick". Unfinished. Read for how it calls the three platforms. |
| [Social Stream Ninja](https://github.com/steveseguin/social_stream) | GPL-3.0 | One chat view for many platforms, as a dock or overlay. |
| [restreamer](https://github.com/datarhei/restreamer) | Apache-2.0 | A full self-hosted relay with a web interface. More than we need. |

Setting title and category from code: Twitch Helix "Modify Channel Information", YouTube "liveBroadcasts", Kick `PATCH /public/v1/channels`. Kick chat arrives as a webhook, which needs a public address.

## Clips

| Project | Licence | Use for us |
|---|---|---|
| [video-use](https://github.com/browser-use/video-use) | MIT | The pattern we follow: an agent edits from a word-timed transcript and writes a cut list. Uses a paid transcription service, which we replace. |
| [OpenClipper](https://github.com/GrepCut/OpenClipper) | MIT | Windows, local transcription, split layouts, caption presets, and a way for an agent to pick clips. Young. Read for layouts and captions. |
| [OpenShorts](https://github.com/mutonby/openshorts) | MIT | Stacked and face-tracked vertical layouts. Depends on paid services when self-hosted. |
| [SupoClip](https://github.com/FujiwaraChoki/supoclip) | Custom, noncommercial | Takes Twitch and Kick recordings. Read only, because of the licence. |
| [auto-editor](https://github.com/WyattBlue/auto-editor) | Unlicense | Cuts silence. Useful for the longer videos. |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | MIT | Transcription with word times on the graphics card. |
| [WhisperX](https://github.com/m-bain/whisperX) | BSD-2-Clause | Tighter word alignment and speaker labels, if needed. |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) | BSD-3-Clause | Finds scene changes. |
| [pysubs2](https://github.com/tkarabela/pysubs2) | MIT | Writes the caption files ffmpeg burns in. |
| [chat-downloader](https://github.com/xenova/chat-downloader) | MIT | Saves chat from Twitch and YouTube. Kick not confirmed. |

Format limits: YouTube Shorts up to 3 minutes, square or vertical, classed automatically. TikTok through its interface up to 3 minutes for every account. Instagram Reels through its interface from 3 seconds to 15 minutes, at most 300 MB.

## Publish

- YouTube: `videos.insert`, about 100 uploads a day. The rule that made uploads from unreviewed projects private was lifted on 2026-11-02 according to the revision history. Check this on the first real upload. A Google sign-in app left in "Testing" loses its login every 7 days. <https://developers.google.com/youtube/v3/revision_history>
- Instagram: publishing Reels needs a professional account and an app with Instagram Login. No review is needed for an account the app's owner manages. The video has to sit at a public address while Instagram fetches it. <https://developers.facebook.com/docs/instagram-platform/content-publishing>
- TikTok: an app that has not passed TikTok's review can only post privately, and the review rejects tools that upload only to accounts their maker manages. The inbox upload leaves the last tap to the person. <https://developers.tiktok.com/doc/content-sharing-guidelines>
- Scripted browsers ([tiktok-uploader](https://github.com/wkaisertexas/tiktok-uploader)) break TikTok's and YouTube's terms and put the account at risk. Not used.

| Project | Licence | Use for us |
|---|---|---|
| [Postiz](https://github.com/gitroomhq/postiz-app) | AGPL-3.0 | A self-hosted scheduler that already talks to all three platforms and has a command-line tool. Still needs our own developer apps. The alternative to writing three small uploaders. |
| [Mixpost](https://github.com/inovector/mixpost) | MIT for the Lite edition | Same idea. Which platforms the free edition covers is not confirmed. |
