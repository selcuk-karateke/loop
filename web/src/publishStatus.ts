/** German labels for publish_status codes (step 7). */

const KNOWN: Record<string, string> = {
  draft: "Wartend / Freigabe fehlt",
  validated: "Freigegeben — bereit",
  queued: "In Warteschlange",
  publishing: "Wird veröffentlicht…",
  published: "Fertig / Veröffentlicht",
  failed: "Fehler",
};

export function formatPublishStatus(status: string | null | undefined): {
  text: string;
  known: boolean;
  code: string;
} {
  const code = (status || "").trim();
  const text = KNOWN[code.toLowerCase()];
  if (text) return { text, known: true, code };
  return {
    text: code ? `${code} · Unbekannt` : "Unbekannt",
    known: false,
    code,
  };
}

function shortDetail(text: string): string {
  const trimmed = text.trim();
  if (trimmed.length <= 180) return trimmed;
  return `${trimmed.slice(0, 177)}…`;
}

/**
 * One YouTube status line: OAuth + Freigabe + Ergebnis
 * (wartend / freigeben / läuft / fertig / Fehler).
 */
export function youtubeStatusLine(input: {
  oauth: { configured?: boolean; authorized?: boolean } | null;
  approved: boolean;
  busy: boolean;
  statusLabel: string | null;
  resultUrl?: string | null;
  platformStatus?: string | null;
  platformError?: string | null;
  errorText?: string | null;
}): string {
  const code = (input.platformStatus || "").trim().toLowerCase();
  const published = Boolean(input.resultUrl) || code === "published";
  const label = input.statusLabel || "";
  const busyPublishing =
    input.busy && /hochladen|veröffentlichen/i.test(label);

  if (code === "failed") {
    const detail = input.platformError || input.errorText;
    return detail ? `Fehler — ${shortDetail(detail)}` : "Fehler";
  }
  if (published) return "Fertig / Veröffentlicht";
  if (busyPublishing || code === "publishing" || code === "queued") {
    if (code === "queued") return "Läuft — In Warteschlange";
    return "Läuft — Wird veröffentlicht…";
  }
  if (!input.oauth) return "Wartend — Status wird geladen…";
  if (!input.oauth.configured) return "Wartend — OAuth-Client fehlt";
  if (!input.oauth.authorized) {
    return input.approved
      ? "Wartend — YouTube nicht verbunden · Freigabe ist gesetzt"
      : "Wartend — YouTube nicht verbunden · Freigabe fehlt";
  }
  if (!input.approved) {
    return "Freigeben — YouTube verbunden · Freigabe fehlt";
  }
  const err = (input.errorText || "").trim();
  if (err && /youtube|upload|veröffentlich/i.test(err)) {
    return `Fehler — ${shortDetail(err)}`;
  }
  return "Freigegeben — bereit · YouTube verbunden";
}
