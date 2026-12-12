"use client";

import {
  Stepper,
  StepperDescription,
  StepperIndicator,
  StepperItem,
  StepperLabel,
  StepperList,
  StepperNext,
  StepperPrevious,
  StepperTrigger,
} from "@/components/ui/stepper";
import { Button } from "@/components/ui/button";
import {
  PIPELINE_STEPS,
  stepIndex,
  type PipelineStepValue,
} from "@/lib/pipeline";
import { ChevronLeft, ChevronRight } from "lucide-react";

type PipelineStepperProps = {
  value: PipelineStepValue;
  onValueChange: (value: PipelineStepValue) => void;
};

export function PipelineStepper({ value, onValueChange }: PipelineStepperProps) {
  const current = stepIndex(value);
  const isFirst = current <= 0;

  return (
    <Stepper
      value={value}
      onValueChange={onValueChange}
      orientation="horizontal"
      steps={PIPELINE_STEPS}
      className="w-full gap-3"
    >
      <StepperList className="gap-0">
        {PIPELINE_STEPS.map((step, index) => (
          <StepperItem
            key={step.value}
            value={step.value}
            completed={index < current}
            defaultTrigger={false}
            className="min-w-0! flex-1 basis-0 sm:min-w-0!"
          >
            <StepperTrigger className="relative z-10 w-full items-center gap-2">
              <StepperIndicator className="relative z-10 shadow-none! group-data-[state=active]:shadow-none!" />
              <span className="flex min-w-0 flex-col items-center gap-1 text-center">
                <StepperLabel className="max-w-full truncate">
                  {step.label}
                </StepperLabel>
                <StepperDescription className="hidden truncate lg:block">
                  {step.description}
                </StepperDescription>
              </span>
            </StepperTrigger>
          </StepperItem>
        ))}
      </StepperList>

      <div className="flex items-center justify-between gap-2">
        {isFirst ? (
          <span className="inline-block min-w-24" aria-hidden />
        ) : (
          <StepperPrevious asChild>
            <Button variant="outline" size="sm">
              <ChevronLeft data-icon="inline-start" />
              Zurück
            </Button>
          </StepperPrevious>
        )}
        <p className="text-xs text-muted-foreground tabular-nums">
          Schritt {current + 1} / {PIPELINE_STEPS.length}
        </p>
        <StepperNext asChild>
          <Button size="sm" variant="outline">
            Nächster Schritt
            <ChevronRight data-icon="inline-end" />
          </Button>
        </StepperNext>
      </div>
    </Stepper>
  );
}
