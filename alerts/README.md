# alerts

Donations from Twitch, YouTube and Kick handled in one place. Each donation shows on stream with a screen effect and can be read aloud.

Status: a playground. You fire test donations by hand from a dev panel or the command line. The connections to the three platforms are not built yet. See the last section.

## What it does

- Takes a donation in one shape that fits all three platforms (`model.py`).
- Picks a tier from its value in US dollars, and decides the headline, the effect and whether to read it aloud (`rules.py`).
- Plays alerts one at a time, in the order they arrived (`queue.py`).
- Shows them on a see-through page that OBS puts over the stream (`web/overlay.*`).
- Reads them aloud with a speech engine on the PC, or with the browser's own voice (`tts.py`).
- Gives you a dev panel to try all of it (`web/dev.*`).
- Writes every accepted donation to the `events` log of the latest session, when a session is open.

## Run the playground

```
uv sync --extra alerts
uv run hub data init         # once: creates data/alerts/rules.toml
uv run hub alerts serve
```

Then open <http://127.0.0.1:8781/dev>. The panel has:

- a form to fire a donation: platform, kind, amount, currency, count, user, message
- one button per tier
- the queue and the history, with skip, clear all, pause and resume
- a live preview of the overlay on grey squares, so you can see what is see-through
- the speech engine in use
- the rules in effect, and the path of the file to edit

From another terminal you can also send a donation or print the rules:

```
uv run hub alerts test --usd 5 --user sam --message "hi"
uv run hub alerts rules
uv run hub alerts stop      # stops the running server from another terminal
```

The server listens on 127.0.0.1 only. It refuses any other `host` setting.

## A donation

| Field | Meaning |
|---|---|
| `id` | The platform's id for the event. Made up when left out. |
| `platform` | `twitch`, `youtube`, `kick` or `test` |
| `kind` | `tip`, `bits`, `sub`, `gift`, `member`, `superchat`, `supersticker` or `kicks` |
| `amount` | The value of one unit. For bits and kicks, how many. May be 0 for a sub, gift or member when the platform gives no price. |
| `currency` | A three-letter code such as `USD`. Left out for bits and kicks. |
| `user` | The name to show. Up to 64 characters. |
| `message` | Up to 500 characters. May be empty. |
| `count` | How many units: the number of gifted subs. 1 for everything else. |

The total is `amount` times `count`. Each platform has its own kinds: Twitch has tip, bits, sub and gift. YouTube has tip, superchat, supersticker, member and gift. Kick has tip, kicks, sub and gift. The `test` platform takes every kind. Anything else is refused with the reason.

## How the rules work

The shipped rules are in `alerts/default_rules.toml`. Your changes go in `data/alerts/rules.toml`. A table in your file replaces only the keys it names. A `[[tiers]]` list in your file replaces the whole list. The server reads the file again when it changes, so an edit applies to the next donation. If the file has a mistake, the last good rules stay in effect and the dev panel shows the mistake.

**Value.** Every donation gets an estimate in US dollars. Bits and kicks use `bits_per_dollar` and `kicks_per_dollar`. Other currencies use the rates you set. Money in a currency with no rate has no estimate: it gets the lowest tier, and it is not read aloud unless `speech.min_usd` is 0.

**Tiers.** A donation gets the highest tier whose `min_usd` it reaches. The lowest tier must start at 0. Each tier has a name, an effect, how many seconds it stays on screen, and whether it speaks.

| Tier | From | Effect | What you see |
|---|---|---|---|
| small | $0 | `banner` | A card drops in at the top. Blue. |
| medium | $5 | `confetti` | The card pops in and paper falls over the whole picture. Pink. |
| big | $20 | `shake` | The card slams in and rattles, with a ring that pulses. Orange. |
| huge | $50 | `spotlight` | The picture darkens and the card sits in the middle with light turning behind it. Gold. |

**Speech.** An alert is read aloud when all of these hold, checked in this order. The dev panel shows which one stopped it.

1. Its tier speaks.
2. It is worth at least `speech.min_usd`.
3. Its message has no blocked word.
4. The same person on the same platform was not read aloud in the last `speech.cooldown_seconds`.

The spoken text is the headline, then the message. It is cut at `speech.max_chars`, at the end of a word.

**Blocked words.** `filter.blocked_words` holds whole words or phrases, in any letter case. A message that has one is hidden and nothing is read aloud. The alert still shows. A name that has one is shown as `filter.hidden_name`. Only whole words count: blocking `ass` does not block `class`.

**Templates.** `templates.headline` has one line per kind, and `default` for the rest. The fields are `{user}`, `{amount}`, `{count}`, `{s}`, `{platform}` and `{tier}`. `{s}` is "s" when the count is not 1. `templates.spoken` can also use `{headline}` and `{message}`.

## Settings

These go under `[alerts]` in `data/config.toml`.

| Key | Default | Meaning |
|---|---|---|
| `port` | `8781` | The port on 127.0.0.1. |
| `bits_per_dollar` | `100` | Twitch pays one cent per bit. |
| `kicks_per_dollar` | `100` | One Kick is worth one cent. |
| `tts_engine` | `"auto"` | `auto`, `windows`, `espeak` or `none`. |
| `[alerts.usd_rates]` | empty | US dollars for one unit of a currency, such as `EUR = 1.08`. |

## Speech engines

| Engine | Used when |
|---|---|
| `windows` | The PC runs Windows. It uses the built-in voices through PowerShell, started with no window. |
| `espeak` | `espeak-ng` is on PATH. |
| `none` | No engine makes audio. The overlay speaks with the browser's own voice. |

`auto` takes the first one that is there, in that order. An engine writes a WAV file and the overlay plays it. If the engine fails, the overlay speaks that alert with the browser's voice.

`speech.voice` in the rules names the voice: on Windows a name such as `Microsoft Zira Desktop`, for espeak-ng a name such as `en-us`. On Windows, a name the engine does not know falls back to the default voice.

## Add it to OBS

1. Start the server: `uv run hub alerts serve`.
2. In OBS, add a source of type Browser.
3. URL: `http://127.0.0.1:8781/overlay`. Width 1920, height 1080.
4. Tick "Control audio via OBS", so the speech goes into the stream's sound.
5. Leave "Shutdown source when not visible" unticked. A source that is shut down does not report the end of an alert, and each alert then waits for the server's timeout.
6. Put the source above the game in the scene.

If OBS started before the server, press Refresh on the source. After that the page reconnects by itself when the server restarts.

While you are live, untick "Sound in this preview" in the dev panel. If you do not, speech plays in OBS and in the panel.

## The server

| Route | What it does |
|---|---|
| `GET /overlay` | The page for OBS. |
| `GET /dev` | The dev panel. |
| `POST /api/donations` | Takes one donation as JSON. Answers with the alert that was decided, or 400 and the reason. |
| `POST /api/control` | `{"action": "skip"}`, `clear`, `pause` or `resume`. |
| `GET /api/state` | The queue, the history, the rules and the engine. |
| `GET /ws` | The same state, sent to every page after each change. The overlay sends `{"type": "done", "key": ...}` when an alert has finished. |
| `GET /audio/<key>.wav` | The speech for the alert on screen or waiting. |

Pause holds the queue: the alert on screen plays to its end and nothing starts after it. If no overlay reports the end of an alert, the server moves on 4 seconds after the alert should have ended.

Donation text comes from strangers. The pages write it as text and never as HTML, and the server sends a content policy that blocks any script that is not its own file. The text never goes on a command line: a speech engine gets it through the environment or standard input. A body over 16 KB is refused. Requests from other websites are refused.

## Tests

```
uv run playwright install chromium    # once, for the browser test
uv run pytest tests/alerts
uv run pytest tests/alerts -m "not e2e"   # without the browser
```

The browser test saves screenshots of the overlay and the dev panel in `tests/alerts/screenshots/`.

## Not checked yet

- The overlay inside OBS. It was tested in headless Chromium only.
- The Windows speech engine on Windows. The tests check the command it builds, not its sound.
- `espeak-ng` itself. The tests use a stand-in program.
- The browser's own voice inside OBS. OBS's browser may have no voices. If an alert is silent there, use one of the engines.

## Not built yet

The connections to the platforms are the next step. Each one turns a platform event into a `Donation` and hands it to the server the same way the dev panel does.

1. Twitch EventSub, for bits, subs and gifted subs.
2. YouTube Super Chat events, for Super Chats, Super Stickers and memberships.
3. Kick webhooks, for Kicks, subs and gifted subs.

Platforms send some events more than once. Dropping a donation whose `id` was already seen belongs to that step too.
