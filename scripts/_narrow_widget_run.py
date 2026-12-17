"""Convert widget renderers to block form with run null-guard; prefix unused panel."""
from __future__ import annotations

import re
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "web" / "src" / "App.tsx"
text = path.read_text(encoding="utf-8")

# Find widgets={{ ... }}
wm = re.search(r"widgets=\{\{", text)
if not wm:
    raise SystemExit("widgets not found")
brace_start = text.find("{", wm.start() + len("widgets="))
depth = 0
k = brace_start
while k < len(text):
    if text[k] == "{":
        depth += 1
    elif text[k] == "}":
        depth -= 1
        if depth == 0:
            brace_end = k + 1
            break
    k += 1
else:
    raise SystemExit("widgets end not found")

widgets_block = text[brace_start:brace_end]
inner = widgets_block[1:-1]  # inside outer { }

NAMES_NEED_RUN = [
    "researchPanel",
    "scenePanel",
    "audioPanel",
    "previewPanel",
    "renderPanel",
    "outputPanel",
]
ALL = ["topicNichePanel"] + NAMES_NEED_RUN


def find_entry(src: str, name: str) -> tuple[int, int, str]:
    m = re.search(rf"{name}:\s*\((?:panel|_panel),\s*(?:run|_run)\)\s*=>\s*", src)
    if not m:
        raise SystemExit(f"missing {name}")
    rest = src[m.end() :]
    if rest.lstrip().startswith("("):
        # expression form => (
        pi = m.end() + rest.find("(")
        d = 0
        for t in range(pi, len(src)):
            if src[t] == "(":
                d += 1
            elif src[t] == ")":
                d -= 1
                if d == 0:
                    return m.start(), t + 1, src[m.start() : t + 1]
    elif rest.lstrip().startswith("{"):
        pi = m.end() + rest.find("{")
        d = 0
        for t in range(pi, len(src)):
            if src[t] == "{":
                d += 1
            elif src[t] == "}":
                d -= 1
                if d == 0:
                    return m.start(), t + 1, src[m.start() : t + 1]
    raise SystemExit(f"bad form for {name}: {rest[:40]!r}")


replacements = []
for name in ALL:
    start, end, entry = find_entry(inner, name)
    if name == "topicNichePanel":
        # just rename panel -> _panel
        new_entry = re.sub(
            rf"^{name}:\s*\(panel,\s*run\)\s*=>",
            f"{name}: (_panel, run) =>",
            entry,
            count=1,
        )
    else:
        # convert => ( body )  to => { if (!run) return null; return ( body ); }
        m = re.match(
            rf"{name}:\s*\((?:panel|_panel),\s*(?:run|_run)\)\s*=>\s*\(",
            entry,
        )
        if m:
            body = entry[m.end() : -1]  # drop trailing )
            new_entry = (
                f"{name}: (_panel, run) => {{\n"
                f"                if (!run) return null;\n"
                f"                return (\n"
                f"{body}\n"
                f"                );\n"
                f"              }}"
            )
        else:
            # already block?
            new_entry = re.sub(
                rf"^{name}:\s*\(panel,",
                f"{name}: (_panel,",
                entry,
                count=1,
            )
            if "if (!run) return null" not in new_entry:
                # insert after => {
                new_entry = re.sub(
                    r"=>\s*\{",
                    "=> {\n                if (!run) return null;",
                    new_entry,
                    count=1,
                )
    replacements.append((start, end, new_entry))

# Apply from end to start
new_inner = inner
for start, end, new_entry in sorted(replacements, key=lambda x: -x[0]):
    new_inner = new_inner[:start] + new_entry + new_inner[end:]

new_widgets = "{" + new_inner + "}"
text = text[:brace_start] + new_widgets + text[brace_end:]
path.write_text(text, encoding="utf-8")
print("narrowed", len(replacements), "widgets")
