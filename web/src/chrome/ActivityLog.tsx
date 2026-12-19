import { useEffect, useRef, useState } from "react";
import { formatProgressPercent, type ActivityState } from "../api";
import { CollapsibleCard } from "./CollapsibleCard";

type LogStatus = "running" | "ok" | "warn" | "error";

type LogLine = {
  id: string;
  /** Stable identity — one row per step, updated in place. */
  key: string;
  at: number;
  status: LogStatus;
  text: string;
  function?: string | null;
};

type ActivityLogProps = {
  activity: ActivityState;
  pendingAction?: string | null;
  jobBusy?: boolean;
  jobStatus?: string | null;
  jobProgressStep?: string | null;
  jobProgress?: number | null;
  error?: string | null;
};

function formatClock(ms: number): string {
  if (!ms) return "--:--:--";
  return new Date(ms).toLocaleTimeString("de-DE", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

/** Collapse minute/% noise so the same step updates in place. */
function stepKey(text: string): string {
  return text
    .replace(/\s*·\s*Minute\s+\d+\s+von\s+\d+/gi, "")
    .replace(/\s+\d+(?:\.\d+)?%\s*$/g, "")
    .replace(/…+$/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

function statusWord(status: LogStatus): string {
  if (status === "running") return "läuft";
  if (status === "ok") return "Erfolg";
  if (status === "warn") return "Warnung";
  return "Error";
}

function statusSymbol(status: LogStatus): string {
  if (status === "running") return "●";
  if (status === "ok") return "✓";
  if (status === "warn") return "⚠";
  return "✕";
}

function statusClass(status: LogStatus): string {
  if (status === "running") return "text-ember";
  if (status === "ok") return "text-emerald-300/90";
  if (status === "warn") return "text-amber-300/95";
  return "text-red-300/95";
}

function withPercent(text: string, pct: number | null | undefined): string {
  if (typeof pct !== "number" || !Number.isFinite(pct) || pct <= 0) {
    return text;
  }
  if (/\d+(?:[.,]\d+)?%$/.test(text.trim())) return text;
  return `${text} · ${formatProgressPercent(pct)}`;
}

export function ActivityLog({
  activity,
  pendingAction,
  jobBusy,
  jobStatus,
  jobProgressStep,
  jobProgress,
  error,
}: ActivityLogProps) {
  const [lines, setLines] = useState<LogLine[]>([
    {
      id: "idle-0",
      key: "idle",
      at: 0,
      status: "ok",
      text: "idle — warte auf Pipeline-Aktion",
    },
  ]);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const prevBusyRef = useRef(false);

  const streaming = Boolean(activity.busy || pendingAction || jobBusy);
  const pct =
    typeof jobProgress === "number"
      ? jobProgress
      : activity.progressPercent;

  // Prefer append-only activity.logLines (full LLM I/O) when present.
  useEffect(() => {
    const ring = activity.logLines ?? [];
    if (ring.length > 0) {
      setLines(
        ring.map((e) => ({
          id: e.id,
          key: e.id,
          at: e.at,
          status: e.status,
          text: e.text,
          function: e.function ?? null,
        })),
      );
      prevBusyRef.current = streaming;
      return;
    }

    const command =
      (pendingAction || activity.label || "").trim() || null;
    const step =
      (jobProgressStep || activity.progressStep || "").trim() || null;
    const now = Date.now();
    const wasBusy = prevBusyRef.current;
    prevBusyRef.current = streaming;

    setLines((prev) => {
      let next = prev.filter((l) => l.key !== "idle");

      const upsert = (
        keyRaw: string,
        text: string,
        status: LogStatus,
      ): void => {
        const key = stepKey(keyRaw) || keyRaw.toLowerCase();
        if (!key) return;
        const idx = next.findIndex((l) => l.key === key);
        if (idx >= 0) {
          const prevLine = next[idx]!;
          // Never downgrade a finished error to ok/running.
          const statusOut =
            prevLine.status === "error" && status !== "error"
              ? "error"
              : status;
          next = [
            ...next.slice(0, idx),
            {
              ...prevLine,
              at: statusOut === "running" ? prevLine.at || now : now,
              status: statusOut,
              text,
            },
            ...next.slice(idx + 1),
          ];
          return;
        }
        next = [
          ...next,
          {
            id: `log-${key}-${now}`,
            key,
            at: now,
            status,
            text,
          },
        ];
      };

      const finishRunning = (to: LogStatus) => {
        next = next.map((l) =>
          l.status === "running" ? { ...l, status: to, at: now } : l,
        );
      };

      if (error) {
        const errText = error.trim();
        const anchor = step || command || "Fehler";
        // Close any open steps, then record the failure once.
        finishRunning("error");
        upsert(anchor, errText, "error");
      } else if (streaming) {
        if (command) {
          upsert(command, withPercent(command, null), "running");
        }
        if (step && (!command || stepKey(step) !== stepKey(command))) {
          // New concrete pipeline step — mark prior open steps ok first.
          const stepK = stepKey(step);
          next = next.map((l) => {
            if (l.status !== "running") return l;
            if (command && l.key === stepKey(command)) return l;
            if (l.key === stepK) return l;
            return { ...l, status: "ok" as const, at: now };
          });
          upsert(step, withPercent(step, pct), "running");
        } else if (step && command && stepKey(step) === stepKey(command)) {
          upsert(command, withPercent(step, pct), "running");
        } else if (jobBusy && jobStatus) {
          upsert(
            `job:${jobStatus}`,
            withPercent(`Job ${jobStatus}`, pct),
            "running",
          );
        }
      } else if (wasBusy) {
        // Transition busy → idle without error: seal open rows as ok.
        finishRunning("ok");
      }

      if (!streaming && !error && next.length === 0) {
        next = [
          {
            id: `idle-${now}`,
            key: "idle",
            at: 0,
            status: "ok",
            text: "idle — kein aktiver Job",
          },
        ];
      }

      // Higher cap so long review traces remain visible when not using logLines.
      return next.slice(-200);
    });
  }, [
    activity.busy,
    activity.label,
    activity.progressStep,
    activity.progressPercent,
    activity.logLines,
    pendingAction,
    jobBusy,
    jobStatus,
    jobProgressStep,
    jobProgress,
    error,
    streaming,
    pct,
  ]);

  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [lines]);

  const lastLine = lines[lines.length - 1];
  const lastText = (lastLine?.text || "").trim();
  const pctBit =
    streaming && typeof pct === "number" && Number.isFinite(pct) && pct > 0
      ? formatProgressPercent(pct)
      : null;
  const collapsedDesc = error
    ? error
    : lastText && !lastText.startsWith("idle")
      ? `${statusSymbol(lastLine?.status ?? "ok")} ${statusWord(lastLine?.status ?? "ok")} · ${lastText}`
      : streaming
        ? pendingAction ||
          jobProgressStep ||
          activity.progressStep ||
          activity.label ||
          "Job aktiv…"
        : "Funktion · Erfolg / Warnung / Error";

  return (
    <CollapsibleCard
      title="Live Log"
      description={collapsedDesc}
      defaultOpen={false}
      data-testid="live-log-panel"
      headerActions={
        <span
          className={`rounded-full px-2 py-0.5 text-xs tabular-nums ${
            error
              ? "bg-red-500/80 text-ink"
              : streaming
                ? "bg-ember text-ink"
                : "bg-panel text-ash ring-1 ring-mist/15"
          }`}
        >
          {error ? "Error" : streaming ? pctBit || "läuft" : "idle"}
        </span>
      }
    >
      <div className="p-4">
        <div ref={scrollerRef} className="live-log" role="log" aria-live="polite">
          <ul className="space-y-2" data-testid="live-log-lines">
            {lines.map((line) => {
              const fn = (line.function || "").trim();
              let body = line.text;
              if (fn && body.startsWith(fn)) {
                body = body.slice(fn.length).replace(/^\s*·\s*/, "") || body;
              }
              return (
              <li
                key={line.id}
                className="break-all whitespace-pre-wrap"
                data-log-status={line.status}
                data-log-function={fn || undefined}
              >
                <span className="text-ash/80">
                  {line.at > 0 ? formatClock(line.at) : "--:--:--"}
                </span>{" "}
                <span
                  className={`inline-flex min-w-[5.5rem] items-center gap-1 font-medium ${statusClass(line.status)}`}
                  title={statusWord(line.status)}
                >
                  <span aria-hidden>{statusSymbol(line.status)}</span>
                  <span>[{statusWord(line.status)}]</span>
                </span>{" "}
                {fn ? (
                  <span className="font-mono text-xs text-mist/70">{fn}</span>
                ) : null}
                {fn ? " · " : null}
                <span
                  className={
                    line.status === "error"
                      ? "text-red-200/90"
                      : line.status === "warn"
                        ? "text-amber-100/90"
                        : line.status === "running"
                          ? "text-mist"
                          : "text-mist/80"
                  }
                >
                  {body}
                </span>
              </li>
              );
            })}
          </ul>
        </div>
      </div>
    </CollapsibleCard>
  );
}
