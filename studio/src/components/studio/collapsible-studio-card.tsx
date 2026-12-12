"use client";

import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";

import {
  Card,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
      className="group/collapse"
      data-testid={testId}
    >
      <Card className={cn("border-border/80 bg-card/70", className)}>
        <CardHeader
          className={cn(
            "border-border/60 group-data-[open]/collapse:border-b",
            "group-data-[closed]/collapse:border-b-0"
          )}
        >
          <div className="flex items-start gap-2">
            <CollapsibleTrigger
              type="button"
              className={cn(
                "flex min-w-0 flex-1 items-start gap-2 rounded-lg text-left outline-none",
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
              <div className="min-w-0 flex-1 space-y-1">
                <CardTitle className="pointer-events-none">{title}</CardTitle>
                {description ? (
                  <CardDescription className="pointer-events-none">
                    {description}
                  </CardDescription>
                ) : null}
              </div>
            </CollapsibleTrigger>
            {headerActions ? (
              <div
                className="flex shrink-0 items-center gap-2"
                onClick={(e) => e.stopPropagation()}
                onKeyDown={(e) => e.stopPropagation()}
              >
                {headerActions}
              </div>
            ) : null}
          </div>
          {openSummary ? (
            <div className="mt-2 hidden group-data-[open]/collapse:block">
              {openSummary}
            </div>
          ) : null}
        </CardHeader>
        <CollapsibleContent className="overflow-hidden data-[closed]:hidden">
          {children}
        </CollapsibleContent>
      </Card>
    </Collapsible>
  );
}
