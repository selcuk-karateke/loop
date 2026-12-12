"use client";

import { useMemo, useState } from "react";

import { JobProgressPanel } from "@/components/studio/job-progress-panel";
import { LiveLogPanel } from "@/components/studio/live-log-panel";
import { MediaCanvas } from "@/components/studio/media-canvas";
import { PipelineStepper } from "@/components/studio/pipeline-stepper";
import { ReviewApproveCards } from "@/components/studio/review-approve-card";
import { StudioShell } from "@/components/studio/studio-shell";
import { Button } from "@/components/ui/button";
import { useSimulatedLiveLog } from "@/hooks/use-simulated-live-log";
import {
  DEMO_MEDIA,
  DEMO_REVIEWS,
  FREIGABE_STEPS,
  PIPELINE_STEPS,
  type PipelineStepValue,
  type ReviewItem,
} from "@/lib/pipeline";

export function StudioApp() {
  const [step, setStep] = useState<PipelineStepValue>("draft");
  const [jobActive, setJobActive] = useState(false);
  const [selectedMediaId, setSelectedMediaId] = useState(DEMO_MEDIA[4].id);
  const [reviews, setReviews] = useState<ReviewItem[]>(DEMO_REVIEWS);

  const stepMeta = useMemo(
    () => PIPELINE_STEPS.find((item) => item.value === step) ?? PIPELINE_STEPS[0],
    [step]
  );

  const liveLog = useSimulatedLiveLog(step, jobActive);

  const stepReviews = useMemo(
    () => reviews.filter((item) => item.step === step),
    [reviews, step]
  );
  const showFreigabe = FREIGABE_STEPS.includes(step);

  return (
    <StudioShell
      title="Warum das Meer nachts leuchtet"
      subtitle={`${stepMeta.label} · ${stepMeta.description}`}
      runId="run_demo_04f2"
      stepRail={<PipelineStepper value={step} onValueChange={setStep} />}
      jobPanel={
        <JobProgressPanel
          label={
            jobActive
              ? `${stepMeta.label}: Demo-Job läuft (simulated)`
              : `${stepMeta.label}: idle — Start erst nach Klick`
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
      stepWorkspace={
        <div
          className={
            showFreigabe
              ? "grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(240px,320px)]"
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
      footer={
        <div className="flex flex-wrap items-center justify-between gap-3 pb-2">
          <p className="max-w-xl text-xs text-muted-foreground">
            Jobs starten nur manuell („Run Demo“). Freigabe sitzt am aktiven
            Schritt (Szenen / Audio / Draft / Final).
          </p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setJobActive(false);
              setStep("thema");
              setReviews(DEMO_REVIEWS);
              setSelectedMediaId(DEMO_MEDIA[0].id);
              liveLog.clear();
            }}
          >
            Demo zurücksetzen
          </Button>
        </div>
      }
    />
  );
}
