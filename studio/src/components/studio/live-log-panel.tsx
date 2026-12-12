"use client";

import { useEffect, useRef } from "react";

import { CollapsibleStudioCard } from "@/components/studio/collapsible-studio-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { LiveLogLine } from "@/hooks/use-simulated-live-log";
import { cn } from "@/lib/utils";

type LiveLogPanelProps = {
  lines: LiveLogLine[];
  activeCommand: string | null;
  running: boolean;
  formatClock: (ms: number) => string;
  onReplay?: () => void;
};

const streamClass: Record<LiveLogLine["stream"], string> = {
  cmd: "text-primary",
  stdout: "text-foreground/90",
  stderr: "text-amber-200/90",
  meta: "text-muted-foreground",
};

const streamTag: Record<LiveLogLine["stream"], string> = {
  cmd: "$",
  stdout: "out",
  stderr: "err",
  meta: "#",
};

export function LiveLogPanel({
  lines,
  activeCommand,
  running,
  formatClock,
  onReplay,
}: LiveLogPanelProps) {
  const scrollerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [lines]);

  return (
    <CollapsibleStudioCard
      data-testid="live-log-panel"
      title="Live Log"
      description="Commands + stdout/stderr (simulated)."
      headerActions={
        <>
          <Badge variant={running ? "default" : "secondary"}>
            {running ? "streaming" : "idle"}
          </Badge>
          {onReplay ? (
            <Button variant="outline" size="sm" type="button" onClick={onReplay}>
              Replay
            </Button>
          ) : null}
        </>
      }
      openSummary={
        activeCommand ? (
          <p
            className="truncate rounded-md border border-border/70 bg-background/50 px-2.5 py-1.5 font-mono text-[11px] text-foreground"
            title={activeCommand}
            data-testid="live-log-active-command"
          >
            <span className="text-muted-foreground">active · </span>
            {activeCommand}
          </p>
        ) : null
      }
    >
      <div className="px-4 pb-4">
        <div
          ref={scrollerRef}
          className="h-64 overflow-y-auto rounded-lg border border-border/60 bg-black/40 p-3 font-mono text-[11px] leading-relaxed sm:h-72"
          role="log"
          aria-live="polite"
          aria-relevant="additions"
        >
          {lines.length === 0 ? (
            <p className="text-muted-foreground">Waiting for first line…</p>
          ) : (
            <ul className="space-y-2">
              {lines.map((line) => (
                <li key={line.id} className="whitespace-pre-wrap break-all">
                  <span className="text-muted-foreground/80">
                    {line.at > 0 ? formatClock(line.at) : "--:--:--"}
                  </span>{" "}
                  <span
                    className={cn(
                      "inline-block min-w-7 font-semibold",
                      streamClass[line.stream]
                    )}
                  >
                    {streamTag[line.stream]}
                  </span>{" "}
                  <span className={streamClass[line.stream]}>{line.text}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </CollapsibleStudioCard>
  );
}
