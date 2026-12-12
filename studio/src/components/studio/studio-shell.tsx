import type { ReactNode } from "react";
import { Film, Settings2 } from "lucide-react";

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
      <header className="border-b border-border/80 bg-card/40 backdrop-blur-sm">
        <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex size-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <Film className="size-4" aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-heading text-sm font-semibold tracking-tight sm:text-base">
                  Loop Studio
                </p>
                <Badge variant="secondary">Prototype</Badge>
              </div>
              <p className="truncate text-xs text-muted-foreground">
                Sleep-Video Pipeline · Kinoforge-inspired shell
              </p>
            </div>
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

      <div className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-4 px-4 py-4 sm:px-6 sm:py-5">
        <section className="rounded-xl border border-border/80 bg-card/50 p-3 sm:p-4">
          <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
            <div>
              <h1 className="font-heading text-lg font-semibold tracking-tight sm:text-xl">
                {title}
              </h1>
              <p className="text-sm text-muted-foreground">{subtitle}</p>
            </div>
          </div>
          {stepRail}
        </section>

        <div className="grid flex-1 gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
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
