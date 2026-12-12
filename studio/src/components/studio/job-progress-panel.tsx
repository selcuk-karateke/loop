"use client";

import { useEffect, useRef, useState } from "react";
import { LoaderCircle, Square } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
    <Card className="border-border/80 bg-card/70">
      <CardHeader className="border-b border-border/60">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              {running ? (
                <LoaderCircle
                  className="size-4 animate-spin text-foreground"
                  aria-hidden
                />
              ) : null}
              Job Progress
            </CardTitle>
            <CardDescription>{label}</CardDescription>
          </div>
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
        </div>
        {activeCommand ? (
          <p
            className="mt-2 truncate rounded-md border border-primary/25 bg-primary/5 px-2.5 py-1.5 font-mono text-[11px] text-foreground"
            title={activeCommand}
            data-testid="job-active-command"
          >
            <span className="text-muted-foreground">cmd · </span>
            {activeCommand}
          </p>
        ) : null}
      </CardHeader>
      <CardContent className="space-y-4 pt-4">
        <Progress value={percent} className="gap-2">
          <div className="flex w-full items-center justify-between gap-2">
            <ProgressLabel>Pipeline</ProgressLabel>
            <ProgressValue />
          </div>
        </Progress>

        <ol className="grid gap-2 sm:grid-cols-2">
          {JOB_PHASES.map((phase, index) => {
            const done = index < activePhase || (!running && percent >= 100);
            const current = index === activePhase && running;
            return (
              <li
                key={phase}
                className={cn(
                  "flex flex-col gap-1 rounded-lg border px-3 py-2 text-sm",
                  done && "border-primary/40 bg-primary/5 text-foreground",
                  current && "border-foreground/30 bg-muted/60 text-foreground",
                  !done &&
                    !current &&
                    "border-border/70 text-muted-foreground"
                )}
                data-active={current ? "true" : undefined}
              >
                <div className="flex items-center gap-2">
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
                </div>
                {current && activeCommand ? (
                  <p className="truncate pl-7 font-mono text-[10px] text-muted-foreground">
                    {activeCommand}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ol>

        {running ? (
          <div className="flex justify-end">
            <Button variant="outline" size="sm" type="button" disabled>
              <Square data-icon="inline-start" className="size-3.5" />
              Abbrechen (Demo)
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
