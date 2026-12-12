"use client";

import { Film, ImageIcon, Music2, Play } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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

export function MediaCanvas({ items, selectedId, onSelect }: MediaCanvasProps) {
  const selected = items.find((item) => item.id === selectedId) ?? items[0];

  return (
    <Card className="border-border/80 bg-card/70">
      <CardHeader className="border-b border-border/60">
        <CardTitle>Media Canvas</CardTitle>
        <CardDescription>
          Vorschau für Stills, Clips und Drafts — Platzhalter, keine echten
          Assets.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 pt-4">
        <div
          className="relative aspect-video overflow-hidden rounded-xl border border-border/70"
          style={{
            background: selected
              ? `linear-gradient(145deg,
                  oklch(0.28 0.04 ${selected.placeholderHue}) 0%,
                  oklch(0.18 0.03 ${selected.placeholderHue + 20}) 55%,
                  oklch(0.12 0.02 ${selected.placeholderHue + 40}) 100%)`
              : undefined,
          }}
        >
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_30%_20%,oklch(1_0_0/0.12),transparent_45%),linear-gradient(to_top,oklch(0_0_0/0.45),transparent_50%)]" />
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 p-6 text-center">
            <div className="flex size-14 items-center justify-center rounded-full border border-white/20 bg-black/35 text-white backdrop-blur-sm">
              <Play className="size-6 fill-current" aria-hidden />
            </div>
            <div>
              <p className="font-heading text-base font-medium text-white sm:text-lg">
                {selected?.title ?? "Kein Medium"}
              </p>
              <p className="mt-1 font-mono text-xs text-white/70">
                {selected?.kind.toUpperCase()}
                {selected?.durationLabel ? ` · ${selected.durationLabel}` : ""}
              </p>
            </div>
          </div>
          {selected ? (
            <Badge
              variant="secondary"
              className="absolute top-3 left-3 bg-black/40 text-white backdrop-blur-sm"
            >
              {statusLabel[selected.status]}
            </Badge>
          ) : null}
        </div>

        <div className="overflow-x-auto pb-1">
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
                    "group w-40 shrink-0 overflow-hidden rounded-lg border text-left transition-colors",
                    active
                      ? "border-primary ring-2 ring-primary/30"
                      : "border-border/80 hover:border-foreground/30"
                  )}
                >
                  <div
                    className="relative aspect-video"
                    style={{
                      background: `linear-gradient(135deg,
                        oklch(0.35 0.05 ${item.placeholderHue}),
                        oklch(0.22 0.04 ${item.placeholderHue + 30}))`,
                    }}
                  >
                    <div className="absolute inset-0 flex items-center justify-center bg-black/15">
                      <Icon className="size-5 text-white/90" aria-hidden />
                    </div>
                  </div>
                  <div className="space-y-1 bg-card px-2.5 py-2">
                    <p className="truncate text-xs font-medium">{item.title}</p>
                    <p className="truncate font-mono text-[10px] text-muted-foreground">
                      {item.kind}
                      {item.durationLabel ? ` · ${item.durationLabel}` : ""}
                    </p>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
