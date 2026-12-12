type StartHereZoneProps = {
  step: number;
  total: number;
  title: string;
  description: string;
  whatNow: string;
  nextHint: string;
  busy?: boolean;
  canAdvance?: boolean;
  onAdvance?: () => void;
  primaryAction?: {
    label: string;
    onClick: () => void;
    disabled?: boolean;
  } | null;
};

export function StartHereZone({
  step,
  total,
  title,
  description,
  whatNow,
  nextHint,
  busy,
  canAdvance = true,
  onAdvance,
  primaryAction,
}: StartHereZoneProps) {
  const isFirst = step <= 1;
  const isLast = step >= total;

  return (
    <section
      id="workflow-start"
      className="studio-start-zone"
      data-testid="workflow-start-zone"
      aria-labelledby="workflow-start-heading"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
                isFirst
                  ? "bg-ember text-ink"
                  : "bg-panel text-ash ring-1 ring-mist/15"
              }`}
            >
              {isFirst ? "Starte hier" : "Aktiver Schritt"}
            </span>
            <span className="font-mono text-xs tabular-nums text-ash">
              {step} / {total}
            </span>
          </div>
          <h2
            id="workflow-start-heading"
            className="font-heading text-lg font-semibold tracking-tight"
          >
            {title}
            <span className="ml-2 text-sm font-normal text-ash">
              · {description}
            </span>
          </h2>
          <p className="max-w-2xl text-sm text-mist/90">{whatNow}</p>
          {busy ? (
            <p className="text-xs text-ash">Job läuft — warte auf Abschluss.</p>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {primaryAction ? (
            <button
              type="button"
              disabled={busy || primaryAction.disabled}
              onClick={primaryAction.onClick}
              className="rounded-lg bg-ember px-3 py-2 text-sm font-semibold text-ink disabled:opacity-40"
              data-testid="workflow-primary"
            >
              {primaryAction.label}
            </button>
          ) : null}
          {!isLast && onAdvance ? (
            <button
              type="button"
              disabled={busy || !canAdvance}
              onClick={onAdvance}
              className={`rounded-lg px-3 py-2 text-sm font-semibold disabled:opacity-40 ${
                primaryAction
                  ? "border border-mist/25 text-mist"
                  : "bg-ember text-ink"
              }`}
              data-testid="workflow-advance"
            >
              {nextHint} →
            </button>
          ) : null}
          {isLast ? (
            <span className="rounded-full border border-mist/20 px-2 py-0.5 text-xs text-ash">
              Pipeline Ende
            </span>
          ) : null}
        </div>
      </div>
    </section>
  );
}
