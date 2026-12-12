export const PIPELINE_STEPS = [
  {
    value: "thema",
    label: "Thema",
    description: "Idee & Look festlegen",
    whatNow: "Thema und Look bestätigen — danach geht’s zur Recherche.",
    nextHint: "Weiter zur Recherche",
    jobRelevant: false,
  },
  {
    value: "recherche",
    label: "Recherche",
    description: "Trends & Quellen",
    whatNow: "Kurz Quellen checken, dann Szenen planen.",
    nextHint: "Weiter zu Szenen",
    jobRelevant: false,
  },
  {
    value: "szenen",
    label: "Szenen",
    description: "Shot-Plan prüfen",
    whatNow: "Shot-Plan im Canvas prüfen und freigeben.",
    nextHint: "Weiter zu Audio",
    jobRelevant: false,
  },
  {
    value: "audio",
    label: "Audio",
    description: "Voice & Ambiente",
    whatNow: "Audio-Mix prüfen und freigeben.",
    nextHint: "Weiter zum Draft",
    jobRelevant: false,
  },
  {
    value: "draft",
    label: "Draft",
    description: "30s-Vorschau",
    whatNow: "Schritt starten, 30s-Draft erzeugen, dann freigeben.",
    nextHint: "Weiter zum Final",
    jobRelevant: true,
  },
  {
    value: "final",
    label: "Final",
    description: "Full-Mix freigeben",
    whatNow: "Final-Mix starten und freigeben.",
    nextHint: "Weiter zum Upload",
    jobRelevant: true,
  },
  {
    value: "upload",
    label: "Upload",
    description: "YouTube / Export",
    whatNow: "Export / Upload — Pipeline fertig.",
    nextHint: "Fertig",
    jobRelevant: false,
  },
] as const;

export type PipelineStepValue = (typeof PIPELINE_STEPS)[number]["value"];

export type MediaThumb = {
  id: string;
  title: string;
  kind: "still" | "clip" | "audio" | "final";
  durationLabel?: string;
  status: "ready" | "pending" | "approved" | "rejected";
  placeholderHue: number;
};

export type ReviewItem = {
  id: string;
  /** Pipeline step where this Freigabe belongs. */
  step: PipelineStepValue;
  title: string;
  subtitle: string;
  status: "pending" | "approved" | "changes";
};

export const DEMO_MEDIA: MediaThumb[] = [
  {
    id: "scene-01",
    title: "Nachtstrand · Establishing",
    kind: "still",
    status: "approved",
    placeholderHue: 210,
  },
  {
    id: "scene-02",
    title: "Wellen · Macro Glow",
    kind: "clip",
    durationLabel: "4.2s",
    status: "ready",
    placeholderHue: 185,
  },
  {
    id: "scene-03",
    title: "Paddel · Light Trail",
    kind: "clip",
    durationLabel: "3.8s",
    status: "pending",
    placeholderHue: 160,
  },
  {
    id: "audio-01",
    title: "Ambient Bed",
    kind: "audio",
    durationLabel: "0:32",
    status: "approved",
    placeholderHue: 265,
  },
  {
    id: "draft-01",
    title: "30s Draft",
    kind: "final",
    durationLabel: "0:30",
    status: "ready",
    placeholderHue: 25,
  },
];

export const DEMO_REVIEWS: ReviewItem[] = [
  {
    id: "rev-script",
    step: "szenen",
    title: "Szenenplan",
    subtitle: "4 Shots · 16s Ziel­länge",
    status: "approved",
  },
  {
    id: "rev-audio",
    step: "audio",
    title: "Audio-Mix",
    subtitle: "Ambient + Soft Piano",
    status: "approved",
  },
  {
    id: "rev-draft",
    step: "draft",
    title: "30s-Draft",
    subtitle: "Wartet auf Freigabe",
    status: "pending",
  },
  {
    id: "rev-final",
    step: "final",
    title: "Final-Mix",
    subtitle: "Full render freigeben",
    status: "pending",
  },
];

/** Steps that show Freigabe beside/under step content. */
export const FREIGABE_STEPS: readonly PipelineStepValue[] = [
  "szenen",
  "audio",
  "draft",
  "final",
];

export function stepIndex(value: PipelineStepValue): number {
  return PIPELINE_STEPS.findIndex((step) => step.value === value);
}
