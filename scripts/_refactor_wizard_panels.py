"""One-shot: rewrite App.tsx step===N panels into ActiveWizardPanel registry."""
from __future__ import annotations

import re
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "web" / "src" / "App.tsx"
text = path.read_text(encoding="utf-8")

STEP_TYPE = {
    1: "topicNiche",
    2: "research",
    3: "scene",
    4: "audio",
    5: "preview",
    6: "render",
    7: "output",
}


def find_blocks(src: str) -> dict[int, tuple[int, int, str]]:
    blocks: dict[int, tuple[int, int, str]] = {}
    for m in re.finditer(
        r'\{mainPanel === "pipeline" && step === (\d+) &&[^\n]*\(', src
    ):
        step = int(m.group(1))
        start = m.start()
        i = m.end() - 1
        depth = 0
        j = i
        while j < len(src):
            c = src[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    if end < len(src) and src[end] == "}":
                        end += 1
                    blocks[step] = (start, end, src[i + 1 : j])
                    break
            j += 1
    return blocks


blocks = find_blocks(text)
if sorted(blocks) != list(range(1, 8)):
    raise SystemExit(f"expected steps 1..7, got {sorted(blocks)}")

first_start = min(a for a, _, _ in blocks.values())
last_end = max(b for _, b, _ in blocks.values())

repls = [
    (r"run\.wizard\?\.scene_selected", 'wizardGet((run.wizard ?? {}) as Record<string, unknown>, "sceneSelected")'),
    (r"run\.wizard\.scene_selected", 'wizardGet((run.wizard ?? {}) as Record<string, unknown>, "sceneSelected")'),
    (r"run\.wizard\.audio_approved === true", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "audioApproved")'),
    (r"run\.wizard\.preview_approved === true", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "previewApproved")'),
    (r"run\.wizard\.preview_approved !== true", '!wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "previewApproved")'),
    (r"run\.wizard\.loop_final_approved === true", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "loopFinalApproved")'),
    (r"run\.wizard\.loop_final_approved !== true", '!wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "loopFinalApproved")'),
    (r"run\.wizard\.is_sample_run", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "isSampleRun")'),
    (r"run\.wizard\?\.is_sample_run", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "isSampleRun")'),
    (r"run\.wizard\.allow_sample_export", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "allowSampleExport")'),
    (r"run\.wizard\?\.allow_sample_export", 'wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "allowSampleExport")'),
    (r"run\.wizard\.thumbnail_selected", 'wizardGet((run.wizard ?? {}) as Record<string, unknown>, "thumbnailSelected")'),
    (r"run\.wizard\?\.thumbnail_selected", 'wizardGet((run.wizard ?? {}) as Record<string, unknown>, "thumbnailSelected")'),
    (r"run\.wizard\.draft_error", 'wizardGet((run.wizard ?? {}) as Record<string, unknown>, "draftError")'),
    (r"run\.wizard\.finalize_mode", 'wizardGetString((run.wizard ?? {}) as Record<string, unknown>, "finalizeMode")'),
    (r"run\.wizard\.clip_gain_db", 'wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb")'),
    (r"w\.scene_selected", 'wizardGet(w as Record<string, unknown>, "sceneSelected")'),
    (r"w\.audio_approved === true", 'wizardGetBool(w as Record<string, unknown>, "audioApproved")'),
    (r"w\.preview_approved === true", 'wizardGetBool(w as Record<string, unknown>, "previewApproved")'),
    (r"w\.loop_final_approved === true", 'wizardGetBool(w as Record<string, unknown>, "loopFinalApproved")'),
]

entries: list[str] = []
for step in range(1, 8):
    _a, _b, body = blocks[step]
    body = body.strip()
    body = re.sub(r"stepId=\{\d+\}", "stepId={panel.id}", body)
    body = re.sub(r'title="[^"]*"', "title={panel.title}", body, count=1)
    body = re.sub(r'description="[^"]*"', "description={panel.description}", body, count=1)
    body = re.sub(r'testId="step-\d+-[^"]*"', "testId={panel.testId}", body, count=1)
    for pat, rep in repls:
        body = re.sub(pat, rep, body)
    ctype = STEP_TYPE[step]
    entries.append(f"      {ctype}: (panel) => (\n{body}\n      )")

renderers = ",\n".join(entries)
replacement = (
    '{mainPanel === "pipeline" ? (\n'
    "          <ActiveWizardPanel\n"
    "            step={step}\n"
    "            run={run}\n"
    "            renderers={{\n"
    f"{renderers}\n"
    "            }}\n"
    "          />\n"
    "        ) : null}"
)

new_text = text[:first_start] + replacement + text[last_end:]

# Drop orphan empty-run hint if still present outside host
new_text = re.sub(
    r'\s*\{step > 1 && !run \? \(\s*<p className="text-ash">[\s\S]*?</p>\s*\) : null\}',
    "\n",
    new_text,
    count=1,
)

if "ActiveWizardPanel" not in new_text:
    new_text = new_text.replace(
        'from "./wizardConfig";',
        'from "./wizardConfig";\nimport { ActiveWizardPanel } from "./wizard/ActiveWizardPanel";',
        1,
    )

path.write_text(new_text, encoding="utf-8")
print("ok steps", sorted(blocks), "bytes", path.stat().st_size)
