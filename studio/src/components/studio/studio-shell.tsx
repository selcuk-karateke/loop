import type { ReactNode } from "react";

import { StudioSettings } from "@/components/studio/studio-settings";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";

type StudioShellProps = {
  title: string;
  subtitle: string;
  runId: string;
  stepRail: ReactNode;
  startZone: ReactNode;
  stepWorkspace: ReactNode;
  jobPanel: ReactNode;
  liveLog?: ReactNode;
  footer?: ReactNode;
  onResetDemo: () => void;
};

export function StudioShell({
  title,
  subtitle,
  runId,
  stepRail,
  startZone,
  stepWorkspace,
  jobPanel,
  liveLog,
  footer,
  onResetDemo,
}: StudioShellProps) {
  return (
    <div className="studio-shell flex min-h-full flex-1 flex-col bg-background text-foreground">
      <header className="border-b border-border/80 bg-card/40">
        <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-3 px-4 py-3 md:px-4 lg:px-6">
          <div className="min-w-0">
            <p className="font-heading text-sm font-semibold tracking-tight md:text-base">
              Loop Studio{" "}
              <Badge variant="secondary" className="align-middle">
                Prototype
              </Badge>
            </p>
            <p className="truncate text-xs text-muted-foreground">
              Sleep-Video Pipeline · ein linearer Workflow
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Badge variant="outline" className="hidden font-mono sm:inline-flex">
              {runId}
            </Badge>
            <StudioSettings runId={runId} onResetDemo={onResetDemo} />
          </div>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-4 px-4 py-4 md:px-4 md:py-4 lg:px-6 lg:py-6">
        <section className="rounded-lg border border-border/80 bg-card/50 p-4">
          <h1 className="font-heading text-lg font-semibold tracking-tight md:text-xl">
            {title}
          </h1>
          <p className="mb-3 text-sm text-muted-foreground">{subtitle}</p>
          {stepRail}
        </section>

        {startZone}

        <div className="flex min-w-0 flex-col gap-4" data-testid="step-flow">
          {stepWorkspace}
          <div className="flex min-w-0 flex-col gap-3">
            <p className="px-0.5 text-xs font-medium tracking-wide text-muted-foreground uppercase">
              Schritt-Tools
            </p>
            {jobPanel}
            {liveLog}
          </div>
        </div>

        {footer ? (
          <>
            <Separator />
            {footer}
          </>
        ) : null}
      </div>
    </div>
  );
}
