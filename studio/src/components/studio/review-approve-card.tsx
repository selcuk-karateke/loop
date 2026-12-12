"use client";

import { Check, RotateCcw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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

export function ReviewApproveCards({
  items,
  onApprove,
  onRequestChanges,
}: ReviewApproveCardsProps) {
  return (
    <Card className="border-border/80 bg-card/70">
      <CardHeader className="border-b border-border/60">
        <CardTitle>Review & Approve</CardTitle>
        <CardDescription>
          Freigaben pro Pipeline-Artefakt — Demo-Interaktion ohne Backend.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 pt-4">
        {items.map((item) => (
          <article
            key={item.id}
            className={cn(
              "rounded-xl border p-3",
              item.status === "approved" && "border-primary/35 bg-primary/5",
              item.status === "pending" && "border-border/80 bg-background/40",
              item.status === "changes" &&
                "border-destructive/35 bg-destructive/5"
            )}
          >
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
            <div className="mt-3 flex flex-wrap gap-2">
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
          </article>
        ))}
      </CardContent>
      <CardFooter className="text-xs text-muted-foreground">
        Kinoforge-inspired: review moments → approve → next stage.
      </CardFooter>
    </Card>
  );
}
