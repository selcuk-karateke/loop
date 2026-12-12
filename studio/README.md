# Loop Studio (UI prototype)

Self-contained Next.js + Tailwind + shadcn prototype for the Loop sleep-video
pipeline. Lives next to the existing Vite app (`../web/`) and FastAPI backend —
those stacks are untouched.

## Run

```bash
cd studio
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Build

```bash
cd studio
npm run build
```

## What’s in here

- Studio shell (header, run id, main/side layout)
- shadcn `@stepper/stepper` with 7 steps: Thema → Recherche → Szenen → Audio → Draft → Final → Upload
- Job progress panel (elapsed, phases, percent, active command)
- Live Log panel — concrete ffmpeg / Higgsfield / OpenRouter / fs commands + stdout/stderr (simulated when no backend)
- Review / approve cards
- Media canvas with placeholder thumbnails and large preview
