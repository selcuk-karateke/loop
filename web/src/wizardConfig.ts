/**
 * Wizard behaviour — typed view over config/wizard.json (shared with pipeline).
 * Field names, endpoints, gates, panels, and canNext live in the JSON.
 */
import raw from "@loop/wizard.json";
import {
  uniqueWidgets,
  type WizardRuleSet,
} from "./wizard/gateRules";

export type { WizardRuleSet };
export { uniqueWidgets };

/** Minimal run shape for gate / canNext evaluation (avoids api.ts cycle). */
export type WizardRunLike = {
  wizard?: Record<string, unknown> | null;
  urls?: { loop?: string | null; full?: string | null } | null;
  assets?: { loop?: string | null } | null;
  status?: { has_loop?: boolean } | null;
};

export type WizardPanelComponentType =
  | "topicNiche"
  | "research"
  | "scene"
  | "audio"
  | "preview"
  | "render"
  | "output";

export type WizardPanelField = {
  key: WizardRunField;
  widget: string;
};

export type WizardPanelDef = {
  id: number;
  title: string;
  milestone: "topic" | "research" | "scene" | "audio" | "preview" | "render" | null;
  componentType: WizardPanelComponentType;
  testId: string;
  description: string;
  requiresRun: boolean;
  fields: WizardPanelField[];
  canNext: WizardRuleSet;
};

type WizardJson = {
  autoResumePreferredRun: boolean;
  skipPreferredResumeKey: string;
  stages: {
    id: number;
    title: string;
    milestone: string | null;
    panel?: {
      componentType: string;
      testId: string;
      description: string;
      requiresRun: boolean;
      fields: { key: string; widget: string }[];
      canNext?: WizardRuleSet;
    };
  }[];
  pipelineMilestones: { id: string; label: string }[];
  runFields: Record<string, string>;
  endpoints: Record<string, string>;
  gates: Record<string, WizardRuleSet>;
  preferredScore: {
    activeJobBonus: number;
    musicBonus: number;
    draftBonus: number;
    midStepBonus: number;
    midStepMin: number;
  };
  stepFloors: {
    afterResearch: number;
    afterScenes: number;
    afterThumbnails: number;
  };
};

const cfg = raw as WizardJson;

export const AUTO_RESUME_PREFERRED_RUN = cfg.autoResumePreferredRun;
export const SKIP_PREFERRED_RESUME_KEY = cfg.skipPreferredResumeKey;

/** Wizard / run JSON keys — always read via these, never raw string literals. */
export const WIZARD_RUN_FIELDS = cfg.runFields as {
  runId: string;
  topic: string;
  look: string;
  nicheId: string;
  matchedNicheId: string;
  recommendedNicheId: string;
  step: string;
  durationMinutes: string;
  musicGainDb: string;
  clipGainDb: string;
  ambientAudioSource: string;
  fullJobId: string;
  sceneSelected: string;
  audioApproved: string;
  previewApproved: string;
  draftApproved: string;
  loopFinalApproved: string;
  thumbnailSelected: string;
  allowSampleExport: string;
  isSampleRun: string;
  notesDe: string;
  sceneOptions: string;
  audioOptions: string;
  thumbnailOptions: string;
  prompts: string;
  promptSource: string;
  promptsEdited: string;
  finalizeMode: string;
  draftError: string;
  youtubePublishApproved: string;
  testMode: string;
  promptSlots: string;
  youtubeVideoId: string;
  youtubeUrl: string;
  audioSource: string;
};

export type WizardRunField = keyof typeof WIZARD_RUN_FIELDS;

export const WIZARD_STAGES = cfg.stages.map((s) => ({
  id: s.id,
  title: s.title,
  milestone: s.milestone as
    | "topic"
    | "research"
    | "scene"
    | "audio"
    | "preview"
    | "render"
    | null,
}));

export const WIZARD_PANELS: WizardPanelDef[] = cfg.stages.map((s) => {
  const p = s.panel;
  if (!p) {
    throw new Error(`wizard.json stage ${s.id} missing panel definition`);
  }
  return {
    id: s.id,
    title: s.title,
    milestone: s.milestone as WizardPanelDef["milestone"],
    componentType: p.componentType as WizardPanelComponentType,
    testId: p.testId,
    description: p.description,
    requiresRun: Boolean(p.requiresRun),
    fields: p.fields.map((f) => ({
      key: f.key as WizardRunField,
      widget: f.widget,
    })),
    canNext: (p.canNext || {}) as WizardRuleSet,
  };
});

export const WIZARD_STEP_MIN = WIZARD_STAGES[0]?.id ?? 1;
export const WIZARD_STEP_MAX =
  WIZARD_STAGES[WIZARD_STAGES.length - 1]?.id ?? 7;

export const WIZARD_ENDPOINTS = cfg.endpoints as {
  runs: string;
  preferredRun: string;
  run: string;
  assetsUpload: string;
  research: string;
  researchCacheClear: string;
  scenesGenerate: string;
  scenesSelect: string;
  prompts: string;
  promptsRegenerate: string;
  audioSource: string;
  audioGenerate: string;
  audioApprove: string;
  audioGain: string;
  audioClipGain: string;
  loopGenerate: string;
  higgsfieldGenerate: string;
  draft: string;
  preview: string;
  previewApprove: string;
  finalLoop: string;
  finalLoopApprove: string;
  thumbnailsGenerate: string;
  thumbnailsSelect: string;
  allowSampleExport: string;
  full: string;
  output: string;
  youtubePrepare: string;
  youtubeApprove: string;
  youtubePublish: string;
  publishStatus: string;
  publishTarget: string;
  publishTargetApprove: string;
  jobs: string;
  jobsCancel: string;
};

export type WizardEndpoint = keyof typeof WIZARD_ENDPOINTS;

export const WIZARD_GATES = cfg.gates as Record<string, WizardRuleSet>;

export const WIZARD_PREFERRED_SCORE = cfg.preferredScore;

export const WIZARD_STEP_FLOORS = cfg.stepFloors;

export const PIPELINE_MILESTONES_CONFIG = cfg.pipelineMilestones;

export type WizardStageId = (typeof WIZARD_STAGES)[number]["id"];

export function getWizardPanel(stepId: number): WizardPanelDef | undefined {
  return WIZARD_PANELS.find((p) => p.id === stepId);
}

export function runHasLoopAsset(run: WizardRunLike | null | undefined): boolean {
  if (!run) return false;
  if (run.status?.has_loop) return true;
  if (run.urls?.loop) return true;
  if (run.assets?.loop) return true;
  return false;
}

export function evaluateWizardRules(
  rules: WizardRuleSet | null | undefined,
  run: WizardRunLike | null,
): boolean {
  if (!rules) return Boolean(run);
  if (rules.always) return true;
  if (!run) return Boolean(rules.allowWithoutRun);
  const w = (run.wizard ?? {}) as Record<string, unknown>;
  if (rules.requireSceneSelected && !wizardGet(w, "sceneSelected")) {
    return false;
  }
  if (rules.requireLoop && !runHasLoopAsset(run)) return false;
  if (rules.requireAudioApproved && !wizardGetBool(w, "audioApproved")) {
    return false;
  }
  if (rules.requirePreviewApproved && !wizardGetBool(w, "previewApproved")) {
    return false;
  }
  if (
    rules.requireLoopFinalApproved &&
    !wizardGetBool(w, "loopFinalApproved")
  ) {
    return false;
  }
  if (rules.requireLoopFinalOrFull) {
    if (!wizardGetBool(w, "loopFinalApproved") && !run.urls?.full) {
      return false;
    }
  }
  return true;
}

/** Stepper unlock — rules from gates in wizard.json. */
export function stepUnlockedByConfig(
  stepId: number,
  run: WizardRunLike | null,
): boolean {
  const gate = WIZARD_GATES[String(stepId)];
  return evaluateWizardRules(gate, run);
}

/** canNext for the active step — rules from panel.canNext in wizard.json. */
export function panelCanNext(
  stepId: number,
  run: WizardRunLike | null,
): boolean {
  const panel = getWizardPanel(stepId);
  if (!panel) return false;
  return evaluateWizardRules(panel.canNext, run);
}

/** Fill `{runId}` / `{jobId}` / `{target}` placeholders in endpoint templates. */
export function wizardUrl(
  endpoint: WizardEndpoint,
  params?: { runId?: string; jobId?: string; target?: string },
): string {
  let path = WIZARD_ENDPOINTS[endpoint];
  if (params?.runId != null) {
    path = path.replaceAll("{runId}", encodeURIComponent(params.runId));
  }
  if (params?.jobId != null) {
    path = path.replaceAll("{jobId}", encodeURIComponent(params.jobId));
  }
  if (params?.target != null) {
    path = path.replaceAll("{target}", encodeURIComponent(params.target));
  }
  return path;
}

/** Read a configured field from a wizard bag (or any plain object). */
export function wizardGet(
  bag: Record<string, unknown> | null | undefined,
  field: WizardRunField,
): unknown {
  if (!bag) return undefined;
  return bag[WIZARD_RUN_FIELDS[field]];
}

export function wizardGetString(
  bag: Record<string, unknown> | null | undefined,
  field: WizardRunField,
): string {
  const v = wizardGet(bag, field);
  return v == null ? "" : String(v);
}

export function wizardGetBool(
  bag: Record<string, unknown> | null | undefined,
  field: WizardRunField,
): boolean {
  return wizardGet(bag, field) === true;
}
