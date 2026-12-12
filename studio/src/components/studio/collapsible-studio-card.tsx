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
  /** Extra controls in the header that should not toggle open/close. */
  headerActions?: ReactNode;
  /** Optional strip under the title row (e.g. active command) — shown only when open. */
  openSummary?: ReactNode;
  children: ReactNode;
  className?: string;
  defaultOpen?: boolean;
  "data-testid"?: string;
};

/**
 * Studio panel card with accordion open/close. Defaults to collapsed.
 * Title renders as h2 for outline consistency under page h1.
 */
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
        "group/collapse overflow-hidden rounded-xl bg-card text-sm text-card-foreground ring-1 ring-foreground/10",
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
              "flex min-w-0 flex-1 basis-[12rem] items-start gap-2 rounded-lg text-left outline-none",
              "transition-colors hover:bg-muted/40",
              "focus-visible:ring-3 focus-visible:ring-ring/50"
            )}
            aria-label="Abschnitt ein-/ausklappen"
          >
            <ChevronDown
              className={cn(
                "mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform duration-200",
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
