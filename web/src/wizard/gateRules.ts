/** Shared gate / canNext rule shape from config/wizard.json. */
export type WizardRuleSet = {
  always?: boolean;
  allowWithoutRun?: boolean;
  requireSceneSelected?: boolean;
  requireLoop?: boolean;
  requireAudioApproved?: boolean;
  requirePreviewApproved?: boolean;
  requireLoopFinalApproved?: boolean;
  requireLoopFinalOrFull?: boolean;
};

export function uniqueWidgets(
  fields: { key: string; widget: string }[],
): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const f of fields) {
    if (seen.has(f.widget)) continue;
    seen.add(f.widget);
    out.push(f.widget);
  }
  return out;
}
