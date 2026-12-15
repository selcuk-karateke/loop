import { useEffect, useRef, useState } from "react";
import type { ActivityState } from "../api";
import { CollapsibleCard } from "./CollapsibleCard";

type LogLine = {
  id: string;
  at: number;
  stream: "meta" | "cmd" | "out" | "err";
  text: string;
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
      at: 0,
      stream: "meta",
      text: "# idle — warte auf Pipeline-Aktion",
    },
  ]);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const lastKeyRef = useRef<string>("");

  useEffect(() => {
    const label =
      pendingAction ||
      jobProgressStep ||
      activity.progressStep ||
      activity.label;
    const key = [
      pendingAction ?? "",
      activity.busy ? "1" : "0",
      jobBusy ? "1" : "0",
      jobStatus ?? "",
      label ?? "",
      jobProgress ?? "",
      error ?? "",
    ].join("|");

    if (key === lastKeyRef.current) return;
    lastKeyRef.current = key;

    const next: LogLine[] = [];
    const now = Date.now();

    if (!activity.busy && !pendingAction && !jobBusy && !error) {
      next.push({
        id: `idle-${now}`,
        at: 0,
        stream: "meta",
        text: "# idle — kein aktiver Job",
      });
    } else {
      if (pendingAction) {
        next.push({
          id: `cmd-${now}`,
          at: now,
          stream: "cmd",
          text: pendingAction,
        });
      }
      if (label && label !== pendingAction) {
        next.push({
          id: `out-${now}`,
          at: now,
          stream: "out",
          text: label,
        });
      }
      if (jobBusy) {
        next.push({
          id: `job-${now}`,
          at: now,
          stream: "meta",
          text: `# langvideo ${jobStatus ?? "running"}${
            typeof jobProgress === "number"
              ? ` · ${Math.round(jobProgress)}%`
              : ""
          }`,
        });
      }
      if (error) {
        next.push({
          id: `err-${now}`,
          at: now,
          stream: "err",
          text: error,
        });
      }
    }

    setLines((prev) => {
      const merged = [...prev.filter((l) => !l.id.startsWith("idle-")), ...next];
      return merged.slice(-80);
    });
  }, [
    activity.busy,
    activity.label,
    activity.progressStep,
    pendingAction,
    jobBusy,
    jobStatus,
    jobProgressStep,
    jobProgress,
    error,
  ]);

  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [lines]);

  const streaming = Boolean(activity.busy || pendingAction || jobBusy);
  const lastLine = lines[lines.length - 1];
  const lastText = (lastLine?.text || "").trim();
  const pct =
    typeof jobProgress === "number"
      ? jobProgress
      : activity.progressPercent;
  const pctBit =
    streaming && typeof pct === "number" && Number.isFinite(pct) && pct > 0
      ? `${Math.round(pct)}%`
      : null;
  const collapsedDesc = error
    ? error
    : lastText && !lastText.startsWith("# idle")
      ? lastText
      : streaming
        ? pendingAction ||
          jobProgressStep ||
          activity.progressStep ||
          activity.label ||
          "Job aktiv…"
        : "Echte Job-/API-Aktivität (kein Simulator).";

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
          {error ? "fehler" : streaming ? pctBit || "streaming" : "idle"}
        </span>
      }
    >
      <div className="p-4">
        <div ref={scrollerRef} className="live-log" role="log" aria-live="polite">
          <ul className="space-y-2">
            {lines.map((line) => (
              <li key={line.id} className="break-all whitespace-pre-wrap">
                <span className="text-ash/80">
                  {line.at > 0 ? formatClock(line.at) : "--:--:--"}
                </span>{" "}
                <span
                  className={
                    line.stream === "cmd"
                      ? "text-ember"
                      : line.stream === "err"
                        ? "text-amber-200/90"
                        : line.stream === "meta"
                          ? "text-ash"
                          : "text-mist/90"
                  }
                >
                  {line.stream === "cmd"
                    ? "$"
                    : line.stream === "err"
                      ? "err"
                      : line.stream === "meta"
                        ? "#"
                        : "out"}
                </span>{" "}
                <span
                  className={
                    line.stream === "cmd"
                      ? "text-ember"
                      : line.stream === "err"
                        ? "text-amber-200/90"
                        : line.stream === "meta"
                          ? "text-ash"
                          : "text-mist/90"
                  }
                >
                  {line.text}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </CollapsibleCard>
  );
}
