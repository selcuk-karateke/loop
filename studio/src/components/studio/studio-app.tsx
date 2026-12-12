"use client";

import { useMemo, useState } from "react";

import { JobProgressPanel } from "@/components/studio/job-progress-panel";
import { MediaCanvas } from "@/components/studio/media-canvas";
import { PipelineStepper } from "@/components/studio/pipeline-stepper";
import { ReviewApproveCards } from "@/components/studio/review-approve-card";
import { StudioShell } from "@/components/studio/studio-shell";
import { Button } from "@/components/ui/button";
import {
  DEMO_MEDIA,
  DEMO_REVIEWS,
  PIPELINE_STEPS,
  type PipelineStepValue,
  type ReviewItem,
} from "@/lib/pipeline";

export function StudioApp() {
  const [step, setStep] = useState<PipelineStepValue>("draft");
  const [selectedMediaId, setSelectedMediaId] = useState(DEMO_MEDIA[4].id);
  const [reviews, setReviews] = useState<ReviewItem[]>(DEMO_REVIEWS);

  const stepMeta = useMemo(
    () => PIPELINE_STEPS.find((item) => item.value === step) ?? PIPELINE_STEPS[0],
    [step]
  );

  const jobRunning = step === "draft" || step === "final";
  const jobPercent = step === "draft" ? 62 : step === "final" ? 38 : 100;
  const activePhase = step === "draft" ? 2 : step === "final" ? 3 : 4;

  return (
    <StudioShell
      title="Warum das Meer nachts leuchtet"
      subtitle={`${stepMeta.label} · ${stepMeta.description}`}
      runId="run_demo_04f2"
      stepRail={<PipelineStepper value={step} onValueChange={setStep} />}
      jobPanel={
        <JobProgressPanel
          label={
            jobRunning
              ? `${stepMeta.label}: Demo-Job läuft`
              : `${stepMeta.label}: kein aktiver Job`
          }
          running={jobRunning}
          percent={jobPercent}
          activePhase={activePhase}
        />
      }
      canvas={
        <MediaCanvas
          items={DEMO_MEDIA}
          selectedId={selectedMediaId}
          onSelect={setSelectedMediaId}
        />
      }
      review={
        <ReviewApproveCards
          items={reviews}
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
      }
      footer={
        <div className="flex flex-wrap items-center justify-between gap-3 pb-2">
          <p className="max-w-xl text-xs text-muted-foreground">
            Self-contained Next.js prototype under <code>studio/</code>. Vite
            app in <code>web/</code> und FastAPI bleiben unberührt.
          </p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setStep("thema");
              setReviews(DEMO_REVIEWS);
              setSelectedMediaId(DEMO_MEDIA[0].id);
            }}
          >
            Demo zurücksetzen
          </Button>
        </div>
      }
    />
  );
}
