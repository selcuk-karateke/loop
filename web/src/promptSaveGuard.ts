/**
 * Deferred blur-save for run prompts: skip while a job is busy, and drop
 * saves invalidated by a newer epoch (job start / in-flight PUT abort).
 */
export function canCommitPromptBlurSave(opts: {
  busy: boolean;
  scheduledEpoch: number;
  currentEpoch: number;
}): boolean {
  if (opts.busy) return false;
  if (opts.scheduledEpoch !== opts.currentEpoch) return false;
  return true;
}
