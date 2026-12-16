"""The language of the avatar engine's page. The engine writes its panel, buttons and messages in Japanese.
With `language = "en"` under [avatar] (the default) the page server adds `addon/english.js`, which replaces those
texts in the page with English from `addon/english.json`. A character adds its own texts (names of its swinging
parts, its own expressions) under [english] in its character.toml. `language = "ja"` leaves the page as it is."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import characters

ADDON = Path(__file__).parent / "addon" / "english.js"
TABLE = Path(__file__).parent / "addon" / "english.json"
SCRIPT_TAG = '<script src="/hub/english.js"></script>'
LANGUAGES = ("en", "ja")


def table(character: str | None = None) -> dict[str, Any]:
    """The English table, with the character's own texts added. Raises ValueError for a bad [english] table."""
    found = json.loads(TABLE.read_text(encoding="utf-8"))
    if character:
        own = characters.options(character).get("english", {})
        if not isinstance(own, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in own.items()):
            raise ValueError(f"character.toml of {character!r}: [english] must hold texts, Japanese = English")
        found["exact"] = {**found["exact"], **own}
    return found


def with_script(page: str, language: str) -> str:
    """The engine's page with the English script added before its end, when the language is English."""
    if language != "en" or SCRIPT_TAG in page:
        return page
    at = page.lower().rfind("</body>")
    return page + SCRIPT_TAG if at < 0 else page[:at] + SCRIPT_TAG + "\n" + page[at:]
