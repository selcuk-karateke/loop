export const STAGE_COPY: Record<
  number,
  { description: string; whatNow: string; nextHint: string }
> = {
  1: {
    description: "Thema & Nische festlegen",
    whatNow:
      "Nische wählen (Katalog oder eigene), Thema nehmen — Look kommt aus der Nische.",
    nextHint: "Weiter zur Recherche",
  },
  2: {
    description: "Trends & Quellen",
    whatNow: "Recherche prüfen, dann zu den Szenen.",
    nextHint: "Weiter zu Szenen",
  },
  3: {
    description: "Shot-Plan prüfen",
    whatNow: "Szene wählen und freigeben.",
    nextHint: "Weiter zu Audio",
  },
  4: {
    description: "Voice & Ambiente",
    whatNow: "Audio prüfen und freigeben.",
    nextHint: "Weiter zum Draft",
  },
  5: {
    description: "30s-Vorschau",
    whatNow: "Draft erzeugen, prüfen und freigeben.",
    nextHint: "Weiter zum Final",
  },
  6: {
    description: "Full-Mix freigeben",
    whatNow: "Final/Full starten und freigeben.",
    nextHint: "Weiter zur Ausgabe",
  },
  7: {
    description: "YouTube / Export",
    whatNow: "Ausgabe prüfen und ggf. hochladen.",
    nextHint: "Fertig",
  },
};
