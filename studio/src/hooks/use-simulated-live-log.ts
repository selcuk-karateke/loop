"use client";

import { useEffect, useRef, useState } from "react";

import {
  buildLiveLogScript,
  type ScriptedLogEvent,
} from "@/lib/live-log-script";
import type { PipelineStepValue } from "@/lib/pipeline";

export type LiveLogLine = {
  id: string;
  at: number;
  stream: ScriptedLogEvent["stream"];
  text: string;
  phaseIndex: number;
};

export type SimulatedLiveLog = {
  lines: LiveLogLine[];
  activePhase: number;
  activeCommand: string | null;
  percent: number;
  running: boolean;
  resetKey: number;
  clear: () => void;
  formatClock: (ms: number) => string;
};

function formatClock(ms: number): string {
  const d = new Date(ms);
  return d.toLocaleTimeString("de-DE", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function useSimulatedLiveLog(
  step: PipelineStepValue,
  jobRunning: boolean
): SimulatedLiveLog {
  const [lines, setLines] = useState<LiveLogLine[]>([]);
  const [activePhase, setActivePhase] = useState(0);
  const [activeCommand, setActiveCommand] = useState<string | null>(null);
  const [percent, setPercent] = useState(jobRunning ? 0 : 100);
  const [resetKey, setResetKey] = useState(0);
  const timersRef = useRef<number[]>([]);

  useEffect(() => {
    timersRef.current.forEach((id) => window.clearTimeout(id));
    timersRef.current = [];
    setLines([]);
    setActiveCommand(null);

    if (!jobRunning) {
      const idle = buildLiveLogScript(step);
      setLines(
        idle.map((event, index) => ({
          id: `idle-${step}-${index}`,
          at: Date.now(),
          stream: event.stream,
          text: event.text,
          phaseIndex: event.phaseIndex,
        }))
      );
      setActivePhase(4);
      setPercent(100);
      return;
    }

    const script = buildLiveLogScript(step);
    setActivePhase(0);
    setPercent(0);

    let cumulative = 0;
    script.forEach((event, index) => {
      cumulative += event.delayMs;
      const timer = window.setTimeout(() => {
        setLines((prev) => [
          ...prev,
          {
            id: `${step}-${resetKey}-${index}`,
            at: Date.now(),
            stream: event.stream,
            text: event.text,
            phaseIndex: event.phaseIndex,
          },
        ]);
        setActivePhase(event.phaseIndex);
        if (event.activeCommand !== undefined) {
          setActiveCommand(event.activeCommand || null);
        }
        if (typeof event.percent === "number") {
          setPercent(event.percent);
        }
      }, cumulative);
      timersRef.current.push(timer);
    });

    return () => {
      timersRef.current.forEach((id) => window.clearTimeout(id));
      timersRef.current = [];
    };
  }, [step, jobRunning, resetKey]);

  return {
    lines,
    activePhase,
    activeCommand,
    percent,
    running: jobRunning,
    resetKey,
    clear: () => setResetKey((k) => k + 1),
    formatClock,
  };
}
