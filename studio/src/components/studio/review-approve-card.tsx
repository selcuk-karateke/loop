"use client";

import { Check, ChevronDown, RotateCcw } from "lucide-react";

import { CollapsibleStudioCard } from "@/components/studio/collapsible-studio-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import type { ReviewItem } from "@/lib/pipeline";
import { cn } from "@/lib/utils";

type ReviewApproveCardsProps = {
  items: ReviewItem[];
  stepLabel?: string;
  onApprove: (id: string) => void;
  onRequestChanges: (id: string) => void;
};

const statusCopy = {
  pending: "Review",
  approved: "Freigegeben",
  changes: "Änderungen",
} as const;

function FreigabeCard({
  item,
  onApprove,
  onRequestChanges,
}: {
  item: ReviewItem;
  onApprove: (id: string) => void;
  onRequestChanges: (id: string) => void;
}) {
  return (
    <Collapsible
      defaultOpen={false}
      className={cn(
        "group/freigabe rounded-lg border",
        item.status === "approved" && "border-primary/35 bg-primary/5",
        item.status === "pending" && "border-border/80 bg-background/40",
        item.status === "changes" && "border-destructive/35 bg-destructive/5"
      )}
      data-testid={`freigabe-card-${item.id}`}
    >
      <CollapsibleTrigger
        type="button"
        className="flex w-full items-start gap-2 px-3 py-3 text-left outline-none hover:bg-muted/30 focus-visible:ring-3 focus-visible:ring-ring/50"
        aria-label={`${item.title} ein-/ausklappen`}
      >
        <ChevronDown
          className={cn(
            "mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform duration-200",
            "group-data-[open]/freigabe:rotate-0 group-data-[closed]/freigabe:-rotate-90"
          )}
          aria-hidden
        />
        <span className="min-w-0 flex-1">
          <span className="flex items-start justify-between gap-2">
            <h3 className="truncate text-sm font-medium">{item.title}</h3>
            <Badge
              variant={
                item.status === "approved"
                  ? "default"
                  : item.status === "changes"
                    ? "destructive"
                    : "secondary"
              }
            >
              {statusCopy[item.status]}
            </Badge>
          </span>
          <span className="mt-0.5 block truncate text-xs text-muted-foreground">
            {item.subtitle}
          </span>
        </span>
      </CollapsibleTrigger>
      <CollapsibleContent className="data-[closed]:hidden">
        <div className="flex flex-wrap gap-2 border-t border-border/50 px-3 py-3">
          <Button
            size="sm"
            variant={item.status === "approved" ? "secondary" : "default"}
            onClick={() => onApprove(item.id)}
            disabled={item.status === "approved"}
          >
            <Check data-icon="inline-start" />
            Freigeben
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => onRequestChanges(item.id)}
          >
            <RotateCcw data-icon="inline-start" />
            Ändern
          </Button>
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}

export function ReviewApproveCards({
  items,
  stepLabel,
  onApprove,
  onRequestChanges,
}: ReviewApproveCardsProps) {
  return (
    <CollapsibleStudioCard
      title="Review & Approve"
      description={
        stepLabel
          ? `Freigabe für Schritt „${stepLabel}“.`
          : "Freigaben für den aktiven Schritt."
      }
      defaultOpen
    >
      <div className="flex flex-col gap-3 p-4">
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Keine Freigabe-Items für diesen Schritt.
          </p>
        ) : (
          items.map((item) => (
            <FreigabeCard
              key={item.id}
              item={item}
              onApprove={onApprove}
              onRequestChanges={onRequestChanges}
            />
          ))
        )}
      </div>
    </CollapsibleStudioCard>
  );
}
