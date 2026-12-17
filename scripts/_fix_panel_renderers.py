"""Fix ActiveWizardPanel renderer signatures: (panel) => (panel, run) =>"""
from pathlib import Path
import re

path = Path(__file__).resolve().parents[1] / "web" / "src" / "App.tsx"
text = path.read_text(encoding="utf-8")

# topicNiche stays optional run; others get (panel, run)
text = text.replace(
    "topicNiche: (panel) => (",
    "topicNiche: (panel, run) => (",
    1,
)
for name in ("research", "scene", "audio", "preview", "render", "output"):
    text = text.replace(
        f"{name}: (panel) => (",
        f"{name}: (panel, run) => (",
        1,
    )

# Fix common unknown cast issues introduced by wizardGet replacements
# typeof X === "number" ? X : number  when X is wizardGet(...)
# Display: String(wizardGet(...))

# clip gain display / value — cast number
text = re.sub(
    r'typeof wizardGet\(\(run\.wizard \?\? \{\}\) as Record<string, unknown>, "clipGainDb"\) === "number"\s*\n\s*\? wizardGet\(\(run\.wizard \?\? \{\}\) as Record<string, unknown>, "clipGainDb"\)',
    'typeof wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb") === "number"\n'
    '                        ? Number(wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb"))',
    text,
)

path.write_text(text, encoding="utf-8")
print("patched renderer signatures")
