"""Rewire App.tsx ActiveWizardPanel to field-driven widgets + config canNext."""
from __future__ import annotations

import re
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "web" / "src" / "App.tsx"
text = path.read_text(encoding="utf-8")

# --- imports ---
text = text.replace(
    """import {
  AUTO_RESUME_PREFERRED_RUN,
  SKIP_PREFERRED_RESUME_KEY,
  WIZARD_GATES,
  WIZARD_RUN_FIELDS,
  WIZARD_STAGES,
  WIZARD_STEP_MAX,
  WIZARD_STEP_MIN,
  wizardGet,
  wizardGetBool,
  wizardGetString,
} from "./wizardConfig";
import { ActiveWizardPanel } from "./wizard/ActiveWizardPanel";
""",
    """import {
  AUTO_RESUME_PREFERRED_RUN,
  SKIP_PREFERRED_RESUME_KEY,
  WIZARD_RUN_FIELDS,
  WIZARD_STAGES,
  WIZARD_STEP_MAX,
  WIZARD_STEP_MIN,
  panelCanNext,
  stepUnlockedByConfig,
  wizardGet,
  wizardGetBool,
  wizardGetString,
} from "./wizardConfig";
import { ActiveWizardPanel } from "./wizard/ActiveWizardPanel";
""",
)

# --- stepUnlocked ---
text = re.sub(
    r"/\*\*\n \* Stepper unlock rules from WIZARD_GATES[\s\S]*?^function stepUnlocked\([\s\S]*?^\}",
    """/** Stepper unlock — gates from config/wizard.json. */
function stepUnlocked(stepId: number, run: RunPayload | null): boolean {
  return stepUnlockedByConfig(stepId, run);
}""",
    text,
    count=1,
    flags=re.M,
)

# --- canNext ---
text = re.sub(
    r"const canNext = useMemo\(\(\) => \{[\s\S]*?\}, \[run, step\]\);",
    """const canNext = useMemo(
    () => panelCanNext(step, run),
    [run, step],
  );""",
    text,
    count=1,
)

# --- rewrite ActiveWizardPanel props ---
# Find renderers={{ ... }} inside ActiveWizardPanel
m = re.search(
    r"<ActiveWizardPanel\s+step=\{step\}\s+run=\{run\}\s+renderers=\{\{",
    text,
)
if not m:
    raise SystemExit("ActiveWizardPanel renderers block not found")

start = m.start()
# find matching close for renderers={{ ... }} then />
i = m.end() - 2  # at {{
# Actually m.end() is after '{{'
depth = 0
j = m.end() - 1  # first '{' of {{
# We need to find the end of renderers={{ ... }}
# Start from first { of {{
pos = text.find("renderers={{", start)
brace_start = pos + len("renderers=")  # points to {{
# parse from first {
k = brace_start
depth = 0
while k < len(text):
    if text[k] == "{":
        depth += 1
    elif text[k] == "}":
        depth -= 1
        if depth == 0:
            # end of outer { of {{ ... }}  — wait, {{ is two braces
            break
    k += 1
# For {{ ... }}, depth starts at 0, first { -> 1, second { -> 2, ... until 0
# Let me re-parse properly
k = brace_start
depth = 0
end_renderers = None
while k < len(text):
    ch = text[k]
    if ch == "{":
        depth += 1
    elif ch == "}":
        depth -= 1
        if depth == 0:
            end_renderers = k + 1
            break
    k += 1
if end_renderers is None:
    raise SystemExit("could not find end of renderers")

# After renderers={{...}} expect \n          />
tail = text[end_renderers : end_renderers + 40]
close_m = re.match(r"\s*\}\s*/>", text[end_renderers:])
if not close_m:
    # pattern: }\n          />  where first } closed renderers prop's JSX expr
    # Actually structure is renderers={{ ... }}  so end_renderers after }} 
    # full: renderers={ { ... } }  — I counted wrong.
    pass

# Simpler: renderers={{ means JSX expr { + object {
# So text is: renderers={{ ... }}
# brace_start at first {  (jsx)
# inner object starts at brace_start+1
jsx_expr_start = brace_start  # '{'
depth = 0
k = jsx_expr_start
while k < len(text):
    if text[k] == "{":
        depth += 1
    elif text[k] == "}":
        depth -= 1
        if depth == 0:
            jsx_expr_end = k + 1
            break
    k += 1
else:
    raise SystemExit("jsx expr end not found")

inner_obj = text[jsx_expr_start + 1 : jsx_expr_end - 1]  # inside JSX { ... }
# inner_obj should start with { for the record
inner_obj = inner_obj.strip()
if not (inner_obj.startswith("{") and inner_obj.endswith("}")):
    raise SystemExit(f"unexpected renderers object: {inner_obj[:80]}")

body = inner_obj[1:-1]  # object entries

# Rename renderer keys and strip StepShell wrapping
RENAME = {
    "topicNiche": "topicNichePanel",
    "research": "researchPanel",
    "scene": "scenePanel",
    "audio": "audioPanel",
    "preview": "previewPanel",
    "render": "renderPanel",
    "output": "outputPanel",
}


def strip_step_shell(entry_body: str) -> str:
    """Remove outer <StepShell>...</StepShell> leaving children + capture status."""
    # Find StepShell ... > children </StepShell>
    m_open = re.search(r"<StepShell\b([^>]*)>", entry_body, re.S)
    if not m_open:
        return entry_body.strip()
    attrs = m_open.group(1)
    status_m = re.search(r"status=\{([\s\S]*?)\}(?=\s*(?:testId|children|>))", attrs)
    # status is multi-line expression - extract status={...} with balanced braces
    status_expr = None
    sm = re.search(r"status=\{", attrs)
    if sm:
        si = sm.end() - 1
        d = 0
        for t in range(si, len(attrs)):
            if attrs[t] == "{":
                d += 1
            elif attrs[t] == "}":
                d -= 1
                if d == 0:
                    status_expr = attrs[si + 1 : t]
                    break
    rest_start = m_open.end()
    # find matching </StepShell>
    close = entry_body.rfind("</StepShell>")
    if close < 0:
        return entry_body.strip()
    children = entry_body[rest_start:close].strip()
    # Also strip trailing Nav if we want it in shell - keep Nav inside children
    return children, status_expr


# Parse object entries at top level by key:
entries = {}
# Find keys like `topicNiche: (panel, run) => (`
for name in RENAME:
    pat = rf"{name}:\s*\(panel,\s*run\)\s*=>\s*\("
    em = re.search(pat, body)
    if not em:
        raise SystemExit(f"missing renderer {name}")
    # balanced paren from the => (
    pi = em.end() - 1
    d = 0
    for t in range(pi, len(body)):
        if body[t] == "(":
            d += 1
        elif body[t] == ")":
            d -= 1
            if d == 0:
                entry_body = body[pi + 1 : t]
                entries[name] = entry_body
                break

status_map = {}
widget_entries = []
for old, new in RENAME.items():
    raw_body = entries[old]
    children, status_expr = strip_step_shell(raw_body)
    if status_expr:
        status_map[old] = status_expr.strip()
    widget_entries.append(f"              {new}: (panel, run) => (\n<>\n{children}\n</>\n              )")

widgets_block = ",\n".join(widget_entries)

# Build statusFor switch from captured status expressions
status_cases = []
for old, expr in status_map.items():
    # map componentType
    ctype = old  # topicNiche etc matches componentType
    status_cases.append(f"                case \"{ctype}\":\n                  return (\n{expr}\n                  );")

status_fn = (
    "            statusFor={(panel) => {\n"
    "              switch (panel.componentType) {\n"
    + "\n".join(status_cases)
    + "\n                default:\n"
    "                  return run ? \"Aktiv\" : \"Offen\";\n"
    "              }\n"
    "            }}"
)

replacement = f"""<ActiveWizardPanel
            step={{step}}
            run={{run}}
{status_fn}
            renderShell={{({{ panel, status, children }}) => (
              <StepShell
                stepId={{panel.id}}
                title={{panel.title}}
                description={{panel.description}}
                status={{status}}
                testId={{panel.testId}}
              >
                {{children}}
              </StepShell>
            )}}
            widgets={{{{
{widgets_block}
            }}}}
          />"""

# Replace from <ActiveWizardPanel through its closing />
# Find end: after jsx_expr_end we have />
rest_after = text[jsx_expr_end:]
cm = re.match(r"\s*/>", rest_after)
if not cm:
    raise SystemExit(f"expected /> after renderers, got {rest_after[:30]!r}")
full_end = jsx_expr_end + cm.end()
# start of ActiveWizardPanel tag
tag_start = text.rfind("<ActiveWizardPanel", 0, jsx_expr_start)
new_text = text[:tag_start] + replacement + text[full_end:]

path.write_text(new_text, encoding="utf-8")
print("wired declarative panels, status cases", len(status_cases))
