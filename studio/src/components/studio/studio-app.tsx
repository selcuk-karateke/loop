"use client";

import { useCallback, useMemo, useRef, useState } from "react";

import { JobProgressPanel } from "@/components/studio/job-progress-panel";
import { LiveLogPanel } from "@/components/studio/live-log-panel";
import { MediaCanvas } from "@/components/studio/media-canvas";
import { PipelineStepper } from "@/components/studio/pipeline-stepper";
import { ReviewApproveCards } from "@/components/studio/review-approve-card";
import { StudioShell } from "@/components/studio/studio-shell";
import { WorkflowStartZone } from "@/components/studio/workflow-start-zone";
import { useSimulatedLiveLog } from "@/hooks/use-simulated-live-log";
import {
  DEMO_MEDIA,
  DEMO_REVIEWS,
  FREIGABE_STEPS,
  PIPELINE_STEPS,
  stepIndex,
  type PipelineStepValue,
  type ReviewItem,
} from "@/lib/pipeline";

function nextStepValue(current: PipelineStepValue): PipelineStepValue | null {
  const i = stepIndex(current);
  if (i < 0 || i >= PIPELINE_STEPS.length - 1) return null;
  return PIPELINE_STEPS[i + 1].value;
}

export function StudioApp() {
  const [step, setStep] = useState<PipelineStepValue>("thema");
  const [jobActive, setJobActive] = useState(false);
  const [jobsDone, setJobsDone] = useState<Partial<Record<PipelineStepValue, boolean>>>(
    {}
  );
  const [selectedMediaId, setSelectedMediaId] = useState(DEMO_MEDIA[0].id);
  const [reviews, setReviews] = useState<ReviewItem[]>(DEMO_REVIEWS);
  const startZoneRef = useRef<HTMLDivElement>(null);

  const focusStartZone = useCallback(() => {
    requestAnimationFrame(() => {
      startZoneRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    });
  }, []);

  const handleJobComplete = useCallback(() => {
    setJobActive(false);
    setJobsDone((prev) => ({ ...prev, [step]: true }));
  }, [step]);

  const liveLog = useSimulatedLiveLog(step, jobActive, handleJobComplete);

  const stepMeta = useMemo(
    () => PIPELINE_STEPS.find((item) => item.value === step) ?? PIPELINE_STEPS[0],
    [step]
  );

  const goToStep = useCallback(
    (value: PipelineStepValue) => {
      setJobActive(false);
      setStep(value);
      focusStartZone();
    },
    [focusStartZone]
  );

  const advance = useCallback(() => {
    const next = nextStepValue(step);
    if (next) goToStep(next);
  }, [goToStep, step]);

  const stepReviews = useMemo(
    () => reviews.filter((item) => item.step === step),
    [reviews, step]
  );
  const showFreigabe = FREIGABE_STEPS.includes(step);
  const jobDone = Boolean(jobsDone[step]);

  return (
    <StudioShell
      title="Warum das Meer nachts leuchtet"
      subtitle={`${stepMeta.label} · ${stepMeta.description}`}
      runId="run_demo_04f2"
      stepRail={
        <PipelineStepper value={step} onValueChange={goToStep} />
      }
      startZone={
        <div ref={startZoneRef}>
          <WorkflowStartZone
            step={step}
            jobRunning={jobActive}
            jobDone={jobDone}
            onAdvance={advance}
            onStartJob={() => setJobActive(true)}
          />
        </div>
      }
      stepWorkspace={
        <div
          className={
            showFreigabe
              ? "grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(240px,280px)]"
              : "grid gap-4"
          }
          data-testid="step-workspace"
        >
          <MediaCanvas
            items={DEMO_MEDIA}
            selectedId={selectedMediaId}
            onSelect={setSelectedMediaId}
          />
          {showFreigabe ? (
            <div className="min-w-0" data-testid="freigabe-slot">
              <ReviewApproveCards
                items={stepReviews}
                stepLabel={stepMeta.label}
                onApprove={(id) =>
                  setReviews((prev) =>
                    prev.map((item) =>
                      item.id === id ? { ...item, status: "approved" } : item
                    )
                  )
                }
                onRequestChanges={(id) =>
                  setReviews((prev) =>
                    prev.map((item) =>
                      item.id === id ? { ...item, status: "changes" } : item
                    )
                  )
                }
              />
            </div>
          ) : null}
        </div>
      }
      jobPanel={
        <JobProgressPanel
          label={
            jobActive
              ? `${stepMeta.label}: Job läuft`
              : jobDone
                ? `${stepMeta.label}: fertig — weiter im Workflow`
                : `${stepMeta.label}: bereit — Start über „Starte hier“`
          }
          running={jobActive}
          percent={liveLog.percent}
          activePhase={liveLog.activePhase}
          activeCommand={liveLog.activeCommand}
          onStart={() => setJobActive(true)}
          onStop={() => setJobActive(false)}
        />
      }
      liveLog={
        <LiveLogPanel
          lines={liveLog.lines}
          activeCommand={liveLog.activeCommand}
          running={liveLog.running}
          formatClock={liveLog.formatClock}
          onReplay={jobActive ? () => liveLog.clear() : undefined}
        />
      }
      onResetDemo={() => {
        setJobActive(false);
        setJobsDone({});
        setStep("thema");
        setReviews(DEMO_REVIEWS);
        setSelectedMediaId(DEMO_MEDIA[0].id);
        liveLog.clear();
        focusStartZone();
      }}
      footer={
        <p className="max-w-xl pb-2 text-xs text-muted-foreground">
          Ein Pfad, sieben Schritte. Primäraktion immer in „Starte hier“.
          Schritt-Tools (Job / Log) nur zur Kontrolle. Reset unter Einstellungen.
        </p>
      }
    />
  );
}
