# The data folder

`hub data init` copies this template to `data/`, which git ignores. Everything personal lives there
and nowhere else: settings, secrets, characters, recordings, login tokens. To move a setup to another
PC or back it up, copy `data/`. To keep it elsewhere, set `STREAMHUB_DATA` to its path.

| Path | Holds |
|---|---|
| `config.toml` | Your settings. Anything not set falls back to `hub/defaults.toml`. |
| `secrets.env` | Stream keys and app credentials. Never commit or paste these. |
| `alerts/rules.toml` | How donations are shown and spoken. |
| `characters/` | Built avatar models, one folder each. A folder can be its own private git repository that also holds the build files. |
| `sessions/` | One folder per stream: recordings, markers, chat, clips. |
| `tokens/` | Login tokens the platforms hand back. |
| `obs/` | OBS scenes and profile generated for this PC. |
| `cache/` | Downloads that can be fetched again. |
