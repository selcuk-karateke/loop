export const STAGE_COPY: Record<
  number,
  { description: string; whatNow: string; nextHint: string }
> = {
  1: {
    description: "Thema und Nische festlegen",
    whatNow:
      "Nische wählen (Katalog oder eigene), Thema eingeben — Look kommt aus der Nische.",
    nextHint: "Weiter zur Recherche",
  },
  2: {
    description: "Recherche",
    whatNow: "Treffer prüfen, dann zu den Szenen.",
    nextHint: "Weiter zu Szenen",
  },
  3: {
    description: "Szene wählen",
    whatNow: "Szenenbild wählen und Clip erzeugen.",
    nextHint: "Weiter zu Audio",
  },
  4: {
    description: "Ton prüfen",
    whatNow: "Umgebungston prüfen und freigeben.",
    nextHint: "Weiter zur Kurzvorschau",
  },
  5: {
    description: "30-Sekunden-Vorschau",
    whatNow: "Kurzvorschau erzeugen, prüfen und freigeben.",
    nextHint: "Weiter zum Endclip",
  },
  6: {
    description: "Endclip und Langvideo",
    whatNow: "1080p-Clip und Langvideo erzeugen und freigeben.",
    nextHint: "Weiter zur Ausgabe",
  },
  7: {
    description: "Ausgabe",
    whatNow: "Dateien prüfen und ggf. hochladen.",
    nextHint: "Fertig",
  },
};
