"use client";

import { useEffect, useRef } from "react";
import { Terminal } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
    <Card className="border-border/80 bg-card/70" data-testid="live-log-panel">
      <CardHeader className="border-b border-border/60">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Terminal className="size-4" aria-hidden />
              Live Log
            </CardTitle>
            <CardDescription>
              Concrete commands + stdout/stderr (simulated — no backend process
              attached).
            </CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant={running ? "default" : "secondary"}>
              {running ? "streaming" : "idle"}
            </Badge>
            {onReplay ? (
              <Button variant="outline" size="sm" type="button" onClick={onReplay}>
                Replay
              </Button>
            ) : null}
          </div>
        </div>
        {activeCommand ? (
          <p
            className="mt-2 truncate rounded-md border border-border/70 bg-background/50 px-2.5 py-1.5 font-mono text-[11px] text-foreground"
            title={activeCommand}
            data-testid="live-log-active-command"
          >
            <span className="text-muted-foreground">active · </span>
            {activeCommand}
          </p>
        ) : null}
      </CardHeader>
      <CardContent className="pt-3">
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
                    {formatClock(line.at)}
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
      </CardContent>
    </Card>
  );
}
