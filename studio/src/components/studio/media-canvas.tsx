"use client";

import { Film, ImageIcon, Music2, Play } from "lucide-react";

import { CollapsibleStudioCard } from "@/components/studio/collapsible-studio-card";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { MediaThumb } from "@/lib/pipeline";

type MediaCanvasProps = {
  items: MediaThumb[];
  selectedId: string;
  onSelect: (id: string) => void;
};

const kindIcon = {
  still: ImageIcon,
  clip: Film,
  audio: Music2,
  final: Play,
} as const;

const statusLabel = {
  ready: "bereit",
  pending: "wartet",
  approved: "ok",
  rejected: "abgelehnt",
} as const;

/**
 * Nested radius scale (studio 4 / 8 / 12):
 * outer = inner + pad → rounded-xl (12) = rounded-lg (8) + p-1 (4).
 * Preview frame, thumb tiles, and selected ring all share this outer radius.
 */
const CANVAS_OUTER = "rounded-xl";
const CANVAS_INNER = "rounded-lg";
const CANVAS_PAD = "p-1";

export function MediaCanvas({ items, selectedId, onSelect }: MediaCanvasProps) {
  const selected = items.find((item) => item.id === selectedId) ?? items[0];

  return (
    <CollapsibleStudioCard
      title="Media Canvas"
      description="Schritt-Medien (Placeholder) — Teil des Pipeline-Schritts."
      defaultOpen
    >
      <div className="flex flex-col gap-4 p-4">
        <div
          className={cn(
            CANVAS_OUTER,
            CANVAS_PAD,
            "border border-border/70 bg-background/40"
          )}
        >
          <div
            className={cn(
              CANVAS_INNER,
              "relative flex aspect-video flex-col items-center justify-center gap-2 overflow-hidden p-4 text-center"
            )}
            style={{
              background: selected
                ? `linear-gradient(145deg,
                  oklch(0.28 0.04 ${selected.placeholderHue}),
                  oklch(0.14 0.03 ${selected.placeholderHue + 30}))`
                : undefined,
            }}
          >
            {selected ? (
              <Badge
                variant="secondary"
                className="absolute top-3 left-3 bg-black/40 text-white"
              >
                {statusLabel[selected.status]}
              </Badge>
            ) : null}
            <p className="font-heading text-base font-medium text-white">
              {selected?.title ?? "Kein Medium"}
            </p>
            <p className="font-mono text-xs text-white/70">
              {selected?.kind.toUpperCase()}
              {selected?.durationLabel ? ` · ${selected.durationLabel}` : ""}
            </p>
          </div>
        </div>

        {/* Pad inside overflow so ring-2 / border aren’t clipped; -m keeps strip aligned */}
        <div className="-m-1 overflow-x-auto p-1">
          <div className="flex w-max gap-3">
            {items.map((item) => {
              const Icon = kindIcon[item.kind];
              const active = item.id === selected?.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelect(item.id)}
                  className={cn(
                    CANVAS_OUTER,
                    CANVAS_PAD,
                    "w-36 shrink-0 text-left transition-colors",
                    active
                      ? "bg-primary/10 ring-2 ring-primary/40 ring-offset-0"
                      : "hover:bg-muted/40"
                  )}
                >
                  <div
                    className={cn(
                      CANVAS_INNER,
                      "overflow-hidden border border-border/80 bg-card/40",
                      active && "border-primary/50"
                    )}
                  >
                    <div
                      className="flex aspect-video items-center justify-center"
                      style={{
                        background: `linear-gradient(135deg,
                        oklch(0.35 0.05 ${item.placeholderHue}),
                        oklch(0.22 0.04 ${item.placeholderHue + 30}))`,
                      }}
                    >
                      <Icon className="size-5 text-white/90" aria-hidden />
                    </div>
                    <div className="space-y-1 px-2 py-2">
                      <p className="truncate text-xs font-medium">{item.title}</p>
                      <p className="truncate font-mono text-[10px] text-muted-foreground">
                        {item.kind}
                        {item.durationLabel ? ` · ${item.durationLabel}` : ""}
                      </p>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </CollapsibleStudioCard>
  );
}
