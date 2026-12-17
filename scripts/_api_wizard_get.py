"""Replace wizard.get(\"snake\") with wizard_get(wizard, \"camel\") in pipeline/api.py."""
from __future__ import annotations

import re
from pathlib import Path

from pipeline.wizard_config import load_wizard_config

api_path = Path(__file__).resolve().parents[1] / "pipeline" / "api.py"
text = api_path.read_text(encoding="utf-8")

fields: dict[str, str] = load_wizard_config().get("runFields") or {}
# reverse: json key -> camel name
rev = {v: k for k, v in fields.items()}

# Also map a few extras used in api that aren't in runFields yet
extra = {
    "test_mode": None,  # skip — not in runFields
    "prompt_slots": None,
    "youtube_video_id": None,
    "youtube_url": None,
    "audio_source": None,
}

pattern = re.compile(
    r"""(_wizard\(manifest\)|wizard)\.get\(\s*[\"']([a-z0-9_]+)[\"']\s*(?:,\s*([^)]+))?\)"""
)


def repl(m: re.Match[str]) -> str:
    target = m.group(1)
    key = m.group(2)
    default = m.group(3)
    camel = rev.get(key)
    if not camel:
        return m.group(0)  # leave unchanged
    bag = "wizard" if target == "wizard" else "_wizard(manifest)"
    if default is not None:
        return f"wizard_get({bag}, \"{camel}\", {default.strip()})"
    return f"wizard_get({bag}, \"{camel}\")"


new_text, n = pattern.subn(repl, text)
print(f"replaced {n} wizard.get calls")

# Ensure wizard_get import exists
if "wizard_get" not in new_text.split("from .wizard_config import")[1][:500]:
    pass  # already imported

api_path.write_text(new_text, encoding="utf-8")
