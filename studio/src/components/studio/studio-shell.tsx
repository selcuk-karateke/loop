import type { ReactNode } from "react";
import { Settings2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";

type StudioShellProps = {
  title: string;
  subtitle: string;
  runId: string;
  stepRail: ReactNode;
  jobPanel: ReactNode;
  liveLog?: ReactNode;
  canvas: ReactNode;
  review: ReactNode;
  footer?: ReactNode;
};

export function StudioShell({
  title,
  subtitle,
  runId,
  stepRail,
  jobPanel,
  liveLog,
  canvas,
  review,
  footer,
}: StudioShellProps) {
  return (
    <div className="studio-shell flex min-h-full flex-1 flex-col bg-background text-foreground">
      <header className="border-b border-border/80 bg-card/40">
        <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-3 px-4 py-3 md:px-5 lg:px-6">
          <div className="min-w-0">
            <p className="font-heading text-sm font-semibold tracking-tight md:text-base">
              Loop Studio{" "}
              <Badge variant="secondary" className="align-middle">
                Prototype
              </Badge>
            </p>
            <p className="truncate text-xs text-muted-foreground">
              Sleep-Video Pipeline
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Badge variant="outline" className="hidden font-mono sm:inline-flex">
              {runId}
            </Badge>
            <Button variant="ghost" size="icon" aria-label="Einstellungen">
              <Settings2 />
            </Button>
          </div>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-4 px-4 py-4 md:px-5 md:py-5 lg:px-6">
        <section className="rounded-xl border border-border/80 bg-card/50 p-3 md:p-4">
          <h1 className="font-heading text-lg font-semibold tracking-tight md:text-xl">
            {title}
          </h1>
          <p className="mb-3 text-sm text-muted-foreground">{subtitle}</p>
          {stepRail}
        </section>

        {/* Tablet+: prefer fluid main; aside caps below 320 to avoid crushing Live Log header */}
        <div className="grid flex-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(240px,280px)]">
          <div className="flex min-w-0 flex-col gap-4">
            {jobPanel}
            {liveLog}
            {canvas}
          </div>
          <aside className="flex min-w-0 flex-col gap-4">{review}</aside>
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
