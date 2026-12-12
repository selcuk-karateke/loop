"use client";

import { ArrowRight, MapPin, Play } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  PIPELINE_STEPS,
  stepIndex,
  type PipelineStepValue,
} from "@/lib/pipeline";

type WorkflowStartZoneProps = {
  step: PipelineStepValue;
  jobRunning: boolean;
  jobDone: boolean;
  onAdvance: () => void;
  onStartJob: () => void;
};

export function WorkflowStartZone({
  step,
  jobRunning,
  jobDone,
  onAdvance,
  onStartJob,
}: WorkflowStartZoneProps) {
  const index = stepIndex(step);
  const meta = PIPELINE_STEPS[index] ?? PIPELINE_STEPS[0];
  const isFirst = index <= 0;
  const isLast = index >= PIPELINE_STEPS.length - 1;
  const needsJob = meta.jobRelevant;
  const showStartJob = needsJob && !jobRunning && !jobDone;
  const canAdvance = !jobRunning && !isLast;

  return (
    <section
      id="workflow-start"
      data-testid="workflow-start-zone"
      className="rounded-lg border border-primary/35 bg-primary/5 p-4"
      aria-labelledby="workflow-start-heading"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            {isFirst ? (
              <Badge className="gap-1">
                <MapPin className="size-3" aria-hidden />
                Starte hier
              </Badge>
            ) : (
              <Badge variant="secondary">Aktiver Schritt</Badge>
            )}
            <span className="font-mono text-xs text-muted-foreground tabular-nums">
              {index + 1} / {PIPELINE_STEPS.length}
            </span>
          </div>
          <h2
            id="workflow-start-heading"
            className="font-heading text-lg font-semibold tracking-tight"
          >
            {meta.label}
            <span className="ml-2 text-sm font-normal text-muted-foreground">
              · {meta.description}
            </span>
          </h2>
          <p className="max-w-2xl text-sm text-foreground/90">{meta.whatNow}</p>
          {jobRunning ? (
            <p className="text-xs text-muted-foreground">
              Job läuft — warte auf Abschluss, dann weiter.
            </p>
          ) : null}
          {needsJob && jobDone && !jobRunning ? (
            <p className="text-xs text-muted-foreground">
              Schritt-Job fertig. Als Nächstes: {meta.nextHint}.
            </p>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {showStartJob ? (
            <Button
              type="button"
              size="sm"
              onClick={onStartJob}
              data-testid="workflow-start-job"
            >
              <Play data-icon="inline-start" className="size-3.5" />
              Schritt starten
            </Button>
          ) : null}
          {canAdvance ? (
            <Button
              type="button"
              size="sm"
              variant={showStartJob ? "outline" : "default"}
              onClick={onAdvance}
              data-testid="workflow-advance"
            >
              {meta.nextHint}
              <ArrowRight data-icon="inline-end" className="size-3.5" />
            </Button>
          ) : null}
          {isLast && !jobRunning ? (
            <Badge variant="outline">Pipeline Ende</Badge>
          ) : null}
        </div>
      </div>
    </section>
  );
}
