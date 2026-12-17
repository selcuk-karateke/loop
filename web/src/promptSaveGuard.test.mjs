/**
 * Quick node check mirroring promptSaveGuard.ts + deferred blur race.
 * Run: node web/src/promptSaveGuard.test.mjs
 */
function canCommitPromptBlurSave(opts) {
  if (opts.busy) return false;
  if (opts.scheduledEpoch !== opts.currentEpoch) return false;
  return true;
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

/** Same sequence as savePromptsFromBlur + wrap flushSync */
function simulateDeferredBlurDuringJob() {
  let busy = false;
  let epoch = 0;
  let putCalled = false;

  // 1) textarea blur (before button click) — schedules deferred save
  const scheduledEpoch = epoch;
  const timer = setTimeout(() => {
    if (
      canCommitPromptBlurSave({
        busy,
        scheduledEpoch,
        currentEpoch: epoch,
      })
    ) {
      putCalled = true;
    }
  }, 0);

  // 2) click "Prompts neu erzeugen" — wrap invalidates + sets busy
  epoch += 1;
  busy = true;

  return new Promise((resolve, reject) => {
    setTimeout(() => {
      clearTimeout(timer);
      try {
        assert(putCalled === false, "blur during job must not call updatePrompts");
        resolve();
      } catch (e) {
        reject(e);
      }
    }, 20);
  });
}

assert(
  canCommitPromptBlurSave({
    busy: false,
    scheduledEpoch: 1,
    currentEpoch: 1,
  }) === true,
  "idle blur may save",
);
assert(
  canCommitPromptBlurSave({
    busy: true,
    scheduledEpoch: 1,
    currentEpoch: 1,
  }) === false,
  "busy job blocks blur PUT",
);
assert(
  canCommitPromptBlurSave({
    busy: false,
    scheduledEpoch: 1,
    currentEpoch: 2,
  }) === false,
  "epoch bump drops deferred blur",
);

await simulateDeferredBlurDuringJob();
console.log("promptSaveGuard: ok (busy blur does not PUT)");
