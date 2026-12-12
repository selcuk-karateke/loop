"use client";

import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";

import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";

type CollapsibleStudioCardProps = {
  title: ReactNode;
  description?: ReactNode;
  headerActions?: ReactNode;
  openSummary?: ReactNode;
  children: ReactNode;
  className?: string;
  defaultOpen?: boolean;
  "data-testid"?: string;
};

export function CollapsibleStudioCard({
  title,
  description,
  headerActions,
  openSummary,
  children,
  className,
  defaultOpen = false,
  "data-testid": testId,
}: CollapsibleStudioCardProps) {
  return (
    <Collapsible
      defaultOpen={defaultOpen}
      className={cn(
        "group/collapse overflow-hidden rounded-lg bg-card text-sm text-card-foreground ring-1 ring-foreground/10",
        className
      )}
      data-testid={testId}
    >
      <div
        className={cn(
          "px-4 py-3 group-data-[open]/collapse:border-b group-data-[open]/collapse:border-border/60"
        )}
      >
        <div className="flex flex-wrap items-start gap-2">
          <CollapsibleTrigger
            type="button"
            className={cn(
              "flex min-w-0 flex-1 basis-48 items-start gap-2 rounded-md text-left outline-none",
              "transition-colors hover:bg-muted/40",
              "focus-visible:ring-3 focus-visible:ring-ring/50"
            )}
            aria-label="Abschnitt ein-/ausklappen"
          >
            <ChevronDown
              className={cn(
                "mt-1 size-4 shrink-0 text-muted-foreground transition-transform duration-200",
                "group-data-[open]/collapse:rotate-0 group-data-[closed]/collapse:-rotate-90"
              )}
              aria-hidden
            />
            <span className="min-w-0 flex-1">
              <h2 className="font-heading text-base leading-snug font-medium">
                {title}
              </h2>
              {description ? (
                <p className="mt-1 text-sm text-muted-foreground">{description}</p>
              ) : null}
            </span>
          </CollapsibleTrigger>
          {headerActions ? (
            <div className="flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
              {headerActions}
            </div>
          ) : null}
        </div>
        {openSummary ? (
          <div className="mt-2 hidden min-w-0 group-data-[open]/collapse:block">
            {openSummary}
          </div>
        ) : null}
      </div>
      <CollapsibleContent className="overflow-hidden data-[closed]:hidden">
        {children}
      </CollapsibleContent>
    </Collapsible>
  );
}
