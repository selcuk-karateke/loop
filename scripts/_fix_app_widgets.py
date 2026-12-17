"""Line-based repair: drop leftover StepShell attrs inside each *Panel widget."""
from __future__ import annotations

import re
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "web" / "src" / "App.tsx"
lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
text = "".join(lines)

# Find widget starts
names = [
    "topicNichePanel",
    "researchPanel",
    "scenePanel",
    "audioPanel",
    "previewPanel",
    "renderPanel",
    "outputPanel",
]

# Build new line list
out: list[str] = []
i = 0
fixed = 0
while i < len(lines):
    line = lines[i]
    m = re.match(
        r"^(\s+)(topicNichePanel|researchPanel|scenePanel|audioPanel|previewPanel|renderPanel|outputPanel):\s*\(panel,\s*run\)\s*=>\s*\(\s*$",
        line,
    )
    if not m:
        out.append(line)
        i += 1
        continue

    # Keep the header line
    out.append(line)
    i += 1
    # Expect <> next
    if i < len(lines) and lines[i].strip() == "<>":
        out.append(lines[i])
        i += 1
    else:
        # unexpected — keep as-is from here
        continue

    # Peek: if next content already looks like real children, keep
    peek = lines[i] if i < len(lines) else ""
    peek_s = peek.lstrip()
    looks_clean = peek_s.startswith("{") or peek_s.startswith("<") or peek_s.startswith("(")
    # But garbage can start with `0` or `,` or quote remnants
    if looks_clean and "testId={panel.testId}" not in "".join(lines[i : i + 15]):
        # topicNiche style — already clean children
        continue

    # Skip until we see a line that is only `>` (with indent) AND we already saw testId
    saw_testid = False
    skipped = []
    while i < len(lines):
        cur = lines[i]
        if "testId={panel.testId}" in cur:
            saw_testid = True
            skipped.append(cur)
            i += 1
            continue
        if saw_testid and cur.strip() == ">":
            i += 1  # drop the >
            fixed += 1
            break
        # Still in garbage
        skipped.append(cur)
        i += 1
        # safety: don't skip forever
        if len(skipped) > 40:
            # restore skipped — failed
            out.extend(skipped)
            break
    else:
        out.extend(skipped)

# Fix statusFor block
text = "".join(out)
status_fn = '''            statusFor={(panel) => {
              switch (panel.componentType) {
                case "topicNiche":
                  return (
                    run
                      ? "Run gestartet"
                      : selectedNicheId && topic.trim()
                        ? topicAccepted
                          ? "Bereit"
                          : "Thema gesetzt"
                        : selectedNicheId
                          ? "Nische gewählt"
                          : "Offen"
                  );
                case "research":
                  return run
                    ? (run.research?.items?.length
                        ? `${(run.research.items ?? []).length} Treffer`
                        : "Offen")
                    : "Offen";
                case "scene":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "sceneSelected",
                    )
                    ? "Szene gewählt"
                    : "Offen";
                case "audio":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "audioApproved",
                    )
                    ? "Freigegeben"
                    : audioOptions.length > 0
                      ? "Prüfen"
                      : "Offen";
                case "preview":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "previewApproved",
                    )
                    ? "Freigegeben"
                    : run?.urls?.draft || run?.urls?.preview
                      ? "Vorschau da"
                      : "Offen";
                case "render":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "loopFinalApproved",
                    )
                    ? "Freigegeben"
                    : run?.urls?.full
                      ? "Langvideo da"
                      : run?.urls?.final_loop
                        ? "1080p-Clip da"
                        : "Offen";
                case "output":
                  return (
                    (run &&
                      wizardGetBool(
                        (run.wizard ?? {}) as Record<string, unknown>,
                        "thumbnailSelected",
                      )) ||
                    run?.urls?.full
                      ? "Bereit"
                      : "Offen"
                  );
                default:
                  return run ? "Aktiv" : "Offen";
              }
            }}'''

sf = re.search(
    r"statusFor=\{\(panel\) => \{[\s\S]*?\n            \}\}",
    text,
)
if not sf:
    raise SystemExit("statusFor not found")
text = text[: sf.start()] + status_fn + text[sf.end() :]

path.write_text(text, encoding="utf-8")
print(f"stripped attr garbage from {fixed} panels; statusFor rewritten")
