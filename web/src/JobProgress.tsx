import { useEffect, useRef, useState } from "react";
import {
  activePhaseIndex,
  formatElapsed,
  formatProgressPercent,
  formatSectionPercent,
  jobPhasesFor,
  phaseCardStats,
  type ActivityState,
  type ProgressSectionEtas,
  type ProgressSections,
} from "./api";

export type JobProgressProps = {
  /** Global request activity (spinner jobs). */
  activity: ActivityState;
  /** Immediate click label before activity starts. */
  pendingAction?: string | null;
  /** Langvideo / dedicated poll overlay. */
  fullJob?: {
    busy: boolean;
    status: string | null;
    progress: number | null;
    step: string | null;
    jobId: string | null;
    startedAt?: number | null;
    onAbort?: () => void;
  } | null;
  /** Cancel any active activity job (Seedance, scenes, …). */
  onCancelJob?: () => void;
  /** Section percents — mapped onto job-specific phase cards. */
  progressSections?: ProgressSections | null;
  progressSectionEtas?: ProgressSectionEtas | null;
  /** Drifted overall remaining seconds (for the active phase card). */
  etaSeconds?: number | null;
  /** Local error with optional step context (from App). */
  error?: string | null;
  errorStep?: string | null;
  errorElapsedMs?: number | null;
  onDismissError?: () => void;
};

function useNow(active: boolean, intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [active, intervalMs]);
  return now;
}

function formatPhaseRemain(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "—";
  return formatElapsed(Math.max(0, seconds) * 1000);
}

export function JobProgressPanel({
  activity,
  pendingAction,
  fullJob,
  onCancelJob,
  progressSections = null,
  progressSectionEtas = null,
  etaSeconds = null,
  error,
  errorStep,
  errorElapsedMs,
  onDismissError,
}: JobProgressProps) {
  const fullBusy = Boolean(fullJob?.busy);
  const busy = Boolean(pendingAction) || activity.busy || fullBusy;
  const label =
    pendingAction ||
    (fullBusy
      ? fullJob?.step ||
        (fullJob?.status === "queued" ? "In Warteschlange" : "Langvideo…")
      : null) ||
    activity.progressStep ||
    activity.label;
  const percent = fullBusy
    ? fullJob?.progress ?? activity.progressPercent
    : activity.progressPercent;
  const status = fullBusy ? fullJob?.status : activity.jobStatus;
  const kindOrLabel =
    (fullBusy ? "full" : activity.jobKind) || label || pendingAction;
  const externalStartedAt = fullBusy
    ? fullJob?.startedAt ?? activity.startedAt
    : activity.startedAt;
  // Fallback clock when pendingAction paints before activity.startedAt
  const localStartRef = useRef<number | null>(null);
  useEffect(() => {
    if (busy) {
      if (localStartRef.current == null) localStartRef.current = Date.now();
    } else {
      localStartRef.current = null;
    }
  }, [busy]);
  const startedAt = externalStartedAt ?? localStartRef.current;
  const now = useNow(busy);
  const elapsedMs =
    busy && startedAt != null
      ? Math.max(0, now - startedAt)
      : errorElapsedMs ?? null;

  const phases = jobPhasesFor(kindOrLabel);
  const phaseIdx = busy
    ? activePhaseIndex(phases, {
        percent: percent ?? null,
        status: status ?? null,
        stepLabel: label ?? null,
        elapsedMs: elapsedMs ?? 0,
      })
    : -1;
  const sections =
    progressSections ?? activity.progressSections;
  const sectionEtas =
    progressSectionEtas ?? activity.progressSectionEtas;
  const cardEta =
    typeof etaSeconds === "number" && Number.isFinite(etaSeconds)
      ? etaSeconds
      : activity.etaSeconds;
  const cardStats = busy
    ? phaseCardStats(phases.length, {
        sections,
        sectionEtas,
        percent: percent ?? null,
        etaSeconds: cardEta,
        phaseIdx,
        useUploadSections: /youtube|upload|publish/.test(
          (kindOrLabel || "").toLowerCase(),
        ),
      })
    : [];

  const showError = Boolean(error);
  if (!busy && !showError) return null;

  const determinate =
    typeof percent === "number" && Number.isFinite(percent) && percent > 0;

  const errorBlock = showError ? (
    <div
      className={
        busy
          ? "job-error mt-4 border-t border-red-500/30 pt-4"
          : "job-error mb-6 animate-panel-in"
      }
      role="alert"
      data-testid="job-error"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-medium text-red-50">Fehler</p>
          {(errorStep || errorElapsedMs != null) && (
            <p className="mt-1 text-xs text-red-200/90">
              {errorStep ? (
                <>
                  Schritt: <span className="text-red-50">{errorStep}</span>
                </>
              ) : null}
              {errorStep && errorElapsedMs != null ? " · " : null}
              {errorElapsedMs != null ? (
                <>nach {formatElapsed(errorElapsedMs)}</>
              ) : null}
            </p>
          )}
          <p className="mt-1 whitespace-pre-wrap text-sm text-red-100">
            {error}
          </p>
        </div>
        {onDismissError ? (
          <button
            type="button"
            className="shrink-0 text-xs text-red-200 underline"
            onClick={onDismissError}
          >
            Schließen
          </button>
        ) : null}
      </div>
    </div>
  ) : null;

  if (!busy) return errorBlock;

  return (
    <div
      className="job-progress animate-panel-in"
      data-testid="job-progress-panel"
      role="status"
      aria-live="polite"
      aria-busy={busy}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-[11px] uppercase tracking-[0.16em] text-ash">
            {fullBusy ? "Langvideo" : "Aktiver Job"}
          </p>
          <p className="mt-1 flex items-center gap-2 font-display text-xl text-glow">
            <span className="spinner text-mist" aria-hidden />
            <span className="truncate">{label || "Arbeitet…"}</span>
          </p>
          {status ? (
            <p className="mt-1 text-xs text-ash">
              Status: <span className="text-mist">{status}</span>
              {fullJob?.jobId || activity.jobId ? (
                <>
                  {" · "}
                  Job {(fullJob?.jobId || activity.jobId || "").slice(0, 8)}…
                </>
              ) : null}
            </p>
          ) : (
            <p className="mt-1 text-xs text-ash">
              Schritte bleiben sichtbar — kein stiller Spinner.
            </p>
          )}
        </div>
        <div className="text-right">
          <p
            className="font-display text-3xl tabular-nums text-mist elapsed-tick"
            data-testid="job-elapsed"
          >
            {elapsedMs != null ? formatElapsed(elapsedMs) : "0:00"}
          </p>
          <p className="text-[11px] uppercase tracking-[0.14em] text-ash">
            bisher
          </p>
          {determinate ? (
            <p className="mt-1 font-display text-2xl text-glow">
              {formatProgressPercent(percent!)}
            </p>
          ) : null}
        </div>
      </div>

      <div
        className="job-progress-track"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={
          determinate ? Math.round(percent! * 10) / 10 : undefined
        }
      >
        {determinate ? (
          <i
            className="job-progress-fill"
            style={{ width: `${Math.max(2, Math.min(100, percent!))}%` }}
          />
        ) : (
          <i className="job-progress-indeterminate" />
        )}
      </div>

      <ol className="job-phases" aria-label="Job-Schritte">
        {phases.map((phase, i) => {
          const done = phaseIdx > i;
          const current = phaseIdx === i;
          const stats = cardStats[i];
          return (
            <li
              key={phase.id}
              className={`job-phase ${
                done ? "is-done" : current ? "is-current" : "is-pending"
              }`}
              data-testid={`job-phase-${phase.id}`}
            >
              <span className="job-phase-mark" aria-hidden>
                {done ? "✓" : current ? "●" : "○"}
              </span>
              <div className="job-phase-body min-w-0 flex-1">
                <span className="job-phase-label">{phase.label}</span>
                {stats ? (
                  <span
                    className="job-phase-meta"
                    data-testid={`job-phase-meta-${phase.id}`}
                  >
                    <span className="tabular-nums">
                      {formatSectionPercent(stats.percent)}
                    </span>
                    <span className="tabular-nums text-ash">
                      {formatPhaseRemain(stats.etaSeconds)}
                    </span>
                  </span>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>

      {(fullBusy && fullJob?.onAbort) || (busy && onCancelJob) ? (
        <div className="mt-3 flex justify-end">
          <button
            type="button"
            data-testid="job-abort"
            onClick={() => {
              if (fullBusy && fullJob?.onAbort) fullJob.onAbort();
              else onCancelJob?.();
            }}
            className="rounded-md border border-mist/30 bg-ink/40 px-4 py-2 text-sm text-mist hover:border-ember/60 hover:text-ember"
          >
            Abbrechen
          </button>
        </div>
      ) : null}

      {errorBlock}
    </div>
  );
}
