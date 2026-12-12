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
  done: boolean;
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

const IDLE_LINES: LiveLogLine[] = [
  {
    id: "idle-0",
    at: 0,
    stream: "meta",
    text: "# idle — kein Job. Starte hier / „Schritt starten“, wenn der Schritt einen Job braucht.",
    phaseIndex: 0,
  },
];

export function useSimulatedLiveLog(
  step: PipelineStepValue,
  jobRunning: boolean,
  onComplete?: () => void
): SimulatedLiveLog {
  const [lines, setLines] = useState<LiveLogLine[]>(IDLE_LINES);
  const [activePhase, setActivePhase] = useState(0);
  const [activeCommand, setActiveCommand] = useState<string | null>(null);
  const [percent, setPercent] = useState(0);
  const [done, setDone] = useState(false);
  const [resetKey, setResetKey] = useState(0);
  const timersRef = useRef<number[]>([]);
  const onCompleteRef = useRef(onComplete);
  const keepOutputRef = useRef(false);
  const prevStepRef = useRef(step);
  onCompleteRef.current = onComplete;

  useEffect(() => {
    timersRef.current.forEach((id) => window.clearTimeout(id));
    timersRef.current = [];
    setActiveCommand(null);

    const stepChanged = prevStepRef.current !== step;
    prevStepRef.current = step;
    if (stepChanged) {
      keepOutputRef.current = false;
      setDone(false);
    }

    if (!jobRunning) {
      if (!keepOutputRef.current) {
        setLines(IDLE_LINES);
        setActivePhase(0);
        setPercent(0);
      }
      return;
    }

    keepOutputRef.current = false;
    const script = buildLiveLogScript(step);
    setLines([]);
    setActivePhase(0);
    setPercent(0);
    setDone(false);

    let cumulative = 0;
    script.forEach((event, index) => {
      cumulative += event.delayMs;
      const isLast = index === script.length - 1;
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
        if (isLast) {
          keepOutputRef.current = true;
          setDone(true);
          onCompleteRef.current?.();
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
    done,
    resetKey,
    clear: () => {
      keepOutputRef.current = false;
      setDone(false);
      setResetKey((k) => k + 1);
    },
    formatClock,
  };
}
