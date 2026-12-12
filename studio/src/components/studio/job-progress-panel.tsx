"use client";

import { useEffect, useRef, useState } from "react";
import { LoaderCircle, Play, Square } from "lucide-react";

import { CollapsibleStudioCard } from "@/components/studio/collapsible-studio-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Progress,
  ProgressLabel,
  ProgressValue,
} from "@/components/ui/progress";
import { JOB_PHASES } from "@/lib/live-log-script";
import { cn } from "@/lib/utils";

type JobProgressPanelProps = {
  label: string;
  running: boolean;
  percent: number;
  activePhase: number;
  activeCommand: string | null;
  onStart: () => void;
  onStop: () => void;
};

function formatElapsed(totalSeconds: number): string {
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function JobProgressPanel({
  label,
  running,
  percent,
  activePhase,
  activeCommand,
  onStart,
  onStop,
}: JobProgressPanelProps) {
  const startedAtRef = useRef<number | null>(null);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!running) {
      startedAtRef.current = null;
      setElapsed(0);
      return;
    }

    startedAtRef.current = Date.now();
    setElapsed(0);

    const tick = () => {
      const startedAt = startedAtRef.current;
      if (startedAt == null) return;
      setElapsed(Math.floor((Date.now() - startedAt) / 1000));
    };

    tick();
    const id = window.setInterval(tick, 250);
    return () => window.clearInterval(id);
  }, [running]);

  return (
    <CollapsibleStudioCard
      title={
        <span className="inline-flex items-center gap-2">
          {running ? (
            <LoaderCircle
              className="size-4 animate-spin text-foreground"
              aria-hidden
            />
          ) : null}
          Job Progress
        </span>
      }
      description={label}
      headerActions={
        <div className="flex items-center gap-2">
          <Badge variant={running ? "default" : "secondary"}>
            {running ? "läuft" : "bereit"}
          </Badge>
          <span
            className="font-mono text-xs tabular-nums text-muted-foreground"
            data-testid="job-elapsed"
            aria-live="polite"
          >
            {formatElapsed(elapsed)}
          </span>
        </div>
      }
      openSummary={
        activeCommand ? (
          <p
            className="truncate rounded-md border border-primary/25 bg-primary/5 px-3 py-2 font-mono text-[11px] text-foreground"
            title={activeCommand}
            data-testid="job-active-command"
          >
            <span className="text-muted-foreground">cmd · </span>
            {activeCommand}
          </p>
        ) : null
      }
    >
      <div className="flex flex-col gap-4 p-4">
        <Progress value={percent} className="flex w-full flex-col gap-2">
          <div className="flex w-full items-center justify-between gap-3">
            <ProgressLabel>Pipeline</ProgressLabel>
            <ProgressValue />
          </div>
        </Progress>

        <ol className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {JOB_PHASES.map((phase, index) => {
            const done = running && index < activePhase;
            const current = index === activePhase && running;
            return (
              <li
                key={phase}
                className={cn(
                  "min-w-0 rounded-lg border px-3 py-3 text-sm",
                  done && "border-primary/40 bg-primary/5 text-foreground",
                  current && "border-foreground/30 bg-muted/60 text-foreground",
                  !done &&
                    !current &&
                    "border-border/70 text-muted-foreground"
                )}
                data-active={current ? "true" : undefined}
              >
                <p className="flex min-w-0 items-center gap-2">
                  <span
                    className={cn(
                      "flex size-5 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold",
                      done && "bg-primary text-primary-foreground",
                      current && "bg-foreground text-background",
                      !done && !current && "bg-muted text-muted-foreground"
                    )}
                  >
                    {done && !current ? "✓" : index + 1}
                  </span>
                  <span className="min-w-0 truncate font-medium">{phase}</span>
                </p>
                {current && activeCommand ? (
                  <p className="mt-2 truncate pl-7 font-mono text-[10px] text-muted-foreground">
                    {activeCommand}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ol>

        <div className="flex items-center justify-end border-t border-border/60 pt-4">
          {running ? (
            <Button
              variant="outline"
              size="sm"
              type="button"
              onClick={onStop}
              data-testid="job-stop"
            >
              <Square data-icon="inline-start" className="size-3.5" />
              Stop
            </Button>
          ) : (
            <Button
              size="sm"
              type="button"
              onClick={onStart}
              data-testid="job-start"
            >
              <Play data-icon="inline-start" className="size-3.5" />
              Schritt starten
            </Button>
          )}
        </div>
      </div>
    </CollapsibleStudioCard>
  );
}
