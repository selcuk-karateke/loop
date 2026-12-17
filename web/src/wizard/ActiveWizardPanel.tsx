import type { ReactNode } from "react";
import type { RunPayload } from "../api";
import {
  getWizardPanel,
  uniqueWidgets,
  type WizardPanelDef,
} from "../wizardConfig";

/**
 * Widget renderer — panel.fields[].widget keys drive which of these run.
 * Each widget is rendered at most once (deduped by uniqueWidgets).
 */
export type WizardWidgetRenderer = (
  panel: WizardPanelDef,
  run: RunPayload | null,
) => ReactNode;

type ActiveWizardPanelProps = {
  step: number;
  run: RunPayload | null;
  /** status line for StepShell — computed by App from run/UI state */
  statusFor?: (panel: WizardPanelDef) => string;
  /** Shell wrapper provided by App (keeps StepShell/Nav in App). */
  renderShell: (args: {
    panel: WizardPanelDef;
    status: string;
    children: ReactNode;
  }) => ReactNode;
  /** Map widget id → renderer; only widgets listed in panel.fields are called. */
  widgets: Record<string, WizardWidgetRenderer>;
};

/**
 * Renders the active step from wizard.json:
 * - picks panel by step id
 * - iterates panel.fields → unique widget ids
 * - calls matching widget renderers (declarative field→UI binding)
 */
export function ActiveWizardPanel({
  step,
  run,
  statusFor,
  renderShell,
  widgets,
}: ActiveWizardPanelProps) {
  const panel = getWizardPanel(step);
  if (!panel) return null;

  if (panel.requiresRun && !run) {
    return (
      <p className="text-ash">
        Leerer Start — Schritt 1 für einen neuen Run, oder Run explizit
        fortsetzen.
      </p>
    );
  }

  const widgetIds = uniqueWidgets(panel.fields);
  const children = (
    <>
      {widgetIds.map((widgetId) => {
        const render = widgets[widgetId];
        if (!render) {
          return (
            <p key={widgetId} className="text-ash" role="alert">
              Fehlendes Widget: {widgetId} (in panel.fields konfiguriert)
            </p>
          );
        }
        return <div key={widgetId}>{render(panel, run)}</div>;
      })}
    </>
  );

  const status = statusFor?.(panel) ?? (run ? "Aktiv" : "Offen");
  return <>{renderShell({ panel, status, children })}</>;
}
