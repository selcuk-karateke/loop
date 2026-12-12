"use client";

import { Check, ChevronDown, RotateCcw } from "lucide-react";

import { CollapsibleStudioCard } from "@/components/studio/collapsible-studio-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardContent, CardFooter } from "@/components/ui/card";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import type { ReviewItem } from "@/lib/pipeline";
import { cn } from "@/lib/utils";

type ReviewApproveCardsProps = {
  items: ReviewItem[];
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
      className="group/freigabe"
      data-testid={`freigabe-card-${item.id}`}
    >
      <article
        className={cn(
          "rounded-xl border",
          item.status === "approved" && "border-primary/35 bg-primary/5",
          item.status === "pending" && "border-border/80 bg-background/40",
          item.status === "changes" && "border-destructive/35 bg-destructive/5"
        )}
      >
        <CollapsibleTrigger
          type="button"
          className="flex w-full items-start gap-2 rounded-xl px-3 py-3 text-left outline-none hover:bg-muted/30 focus-visible:ring-3 focus-visible:ring-ring/50"
          aria-label={`${item.title} ein-/ausklappen`}
        >
          <ChevronDown
            className={cn(
              "mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform duration-200",
              "group-data-[open]/freigabe:rotate-0 group-data-[closed]/freigabe:-rotate-90"
            )}
            aria-hidden
          />
          <div className="min-w-0 flex-1">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h3 className="truncate text-sm font-medium">{item.title}</h3>
                <p className="truncate text-xs text-muted-foreground">
                  {item.subtitle}
                </p>
              </div>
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
            </div>
          </div>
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
      </article>
    </Collapsible>
  );
}

export function ReviewApproveCards({
  items,
  onApprove,
  onRequestChanges,
}: ReviewApproveCardsProps) {
  return (
    <CollapsibleStudioCard
      title="Review & Approve"
      description="Freigaben pro Pipeline-Artefakt — Demo-Interaktion ohne Backend."
    >
      <CardContent className="space-y-3 pt-4">
        {items.map((item) => (
          <FreigabeCard
            key={item.id}
            item={item}
            onApprove={onApprove}
            onRequestChanges={onRequestChanges}
          />
        ))}
      </CardContent>
      <CardFooter className="text-xs text-muted-foreground">
        Kinoforge-inspired: review moments → approve → next stage.
      </CardFooter>
    </CollapsibleStudioCard>
  );
}
