import { useEffect, useRef, useState } from "react";
import { currentRun } from "./data/run";

export default function App() {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [approved, setApproved] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    return () => {
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
    };
  }, []);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) void v.play();
    else v.pause();
  };

  const copyContinue = async () => {
    try {
      await navigator.clipboard.writeText(currentRun.continueCommand);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="min-h-screen bg-ink text-mist">
      <header className="absolute inset-x-0 top-0 z-20 flex items-center justify-between px-5 py-5 md:px-10">
        <p className="font-display text-2xl tracking-tight text-glow md:text-3xl">
          {currentRun.brand}
        </p>
        <p className="text-xs uppercase tracking-[0.22em] text-ash">
          Preview · nicht veröffentlicht
        </p>
      </header>

      <section className="relative isolate min-h-[100svh] overflow-hidden">
        <video
          ref={videoRef}
          className="absolute inset-0 h-full w-full object-cover"
          src={currentRun.media.preview}
          poster={currentRun.media.scene}
          playsInline
          loop
          muted={false}
          preload="metadata"
        />
        <div
          className="ember-glow pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(ellipse 70% 55% at 70% 60%, rgba(232,161,90,0.28), transparent 60%)",
          }}
        />
        <div className="absolute inset-0 bg-gradient-to-t from-ink via-ink/55 to-ink/30" />

        <div className="relative z-10 flex min-h-[100svh] flex-col justify-end px-5 pb-12 pt-28 md:px-10 md:pb-16">
          <p className="animate-rise font-display text-5xl leading-[0.95] text-glow md:text-7xl lg:text-8xl">
            {currentRun.brand}
          </p>
          <h1 className="animate-rise-delay mt-5 max-w-2xl font-display text-2xl font-medium leading-snug text-mist md:text-4xl">
            {currentRun.title}
          </h1>
          <p className="animate-rise-delay mt-4 max-w-xl text-base text-ash md:text-lg">
            {currentRun.description}
          </p>
          <div className="animate-reveal mt-8 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={togglePlay}
              className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink transition hover:bg-glow focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ember"
            >
              {playing ? "Pause" : "Vorschau abspielen"}
            </button>
            <a
              href="#freigabe"
              className="rounded-md border border-mist/25 bg-ink/40 px-5 py-3 text-sm font-semibold text-mist backdrop-blur transition hover:border-ember/60 hover:text-glow"
            >
              Zur Freigabe
            </a>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-5xl px-5 py-16 md:px-10 md:py-24">
        <h2 className="font-display text-3xl text-glow md:text-4xl">
          QC · {currentRun.qc.passed ? "bestanden" : "offen"}
        </h2>
        <p className="mt-3 max-w-2xl text-ash">
          Automatische Prüfung auf Stille und Streams. Freeze-Events sind bei
          Ambient-Loops nur Hinweis, keine harte Sperre.
        </p>
        <dl className="mt-10 grid grid-cols-2 gap-x-6 gap-y-8 sm:grid-cols-4">
          <Stat label="Dauer" value={`${currentRun.previewSeconds}s`} />
          <Stat label="Loudness" value={`${currentRun.qc.loudnessI} LUFS`} />
          <Stat label="True Peak" value={`${currentRun.qc.truePeak} dB`} />
          <Stat
            label="Freeze / Silence"
            value={`${currentRun.qc.freezeEvents} / ${currentRun.qc.silenceEvents}`}
          />
        </dl>
      </section>

      <section className="border-y border-mist/10 bg-panel px-5 py-16 md:px-10 md:py-20">
        <div className="mx-auto max-w-5xl">
          <h2 className="font-display text-3xl text-glow md:text-4xl">
            Erzeugt mit
          </h2>
          <ul className="mt-8 space-y-4">
            {currentRun.services.map((s) => (
              <li
                key={s.name}
                className="flex flex-col gap-1 border-b border-mist/10 pb-4 sm:flex-row sm:items-baseline sm:justify-between"
              >
                <span className="font-medium text-mist">{s.name}</span>
                <span className="text-sm text-ash">{s.detail}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section
        id="freigabe"
        className="mx-auto max-w-5xl px-5 py-16 md:px-10 md:py-24"
      >
        <h2 className="font-display text-3xl text-glow md:text-4xl">
          Freigabe für Full-Render
        </h2>
        <p className="mt-3 max-w-2xl text-ash">
          Nach Freigabe baut die CLI das lange {currentRun.durationMinutesTarget}
          -Minuten-1080p aus denselben Rohdateien — ohne neue Higgsfield-Credits.
          Upload bleibt manuell.
        </p>

        <div className="mt-10 flex flex-col gap-4 sm:flex-row sm:items-center">
          <button
            type="button"
            onClick={() => setApproved(true)}
            className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink transition hover:bg-glow"
          >
            Vorschau freigeben
          </button>
          {approved ? (
            <p className="text-sm text-glow">
              Freigegeben · Continue-Befehl kopieren und lokal ausführen.
            </p>
          ) : (
            <p className="text-sm text-ash">Noch keine Freigabe.</p>
          )}
        </div>

        <div className="mt-8 overflow-x-auto rounded-md border border-mist/15 bg-ink px-4 py-4">
          <code className="text-sm text-mist">{currentRun.continueCommand}</code>
        </div>
        <button
          type="button"
          onClick={copyContinue}
          className="mt-3 text-sm font-medium text-ember underline-offset-4 hover:underline"
        >
          {copied ? "Kopiert" : "Befehl kopieren"}
        </button>

        <p className="mt-12 text-xs uppercase tracking-[0.18em] text-ash">
          Run {currentRun.runId} · Stage {currentRun.stage}
        </p>
      </section>

      <footer className="border-t border-mist/10 px-5 py-8 text-sm text-ash md:px-10">
        <p>
          {currentRun.brand} zeigt die Pipeline-Vorschau. Kein YouTube-Upload, kein
          Editor — nur Review vor dem Full-Render.
        </p>
      </footer>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-[0.18em] text-ash">{label}</dt>
      <dd className="mt-2 font-display text-2xl text-mist">{value}</dd>
    </div>
  );
}
