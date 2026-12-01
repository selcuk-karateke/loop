export const currentRun = {
  brand: "Schlafvideo",
  topic: "Regen & Kamin",
  title: "Regen am Kamin — Cozy Sleep Ambience",
  description:
    "Sanfter Regen an den Fenstern, knisterndes Kaminfeuer und warmes Amberlicht. Ein ruhiger Loop für tiefen Schlaf — ohne Stimme, ohne Schnitte.",
  tags: ["sleep", "rain", "fireplace", "cozy", "ambient", "no commentary"],
  runId: "regen-kamin-20261201-224807",
  stage: "preview",
  durationMinutesTarget: 60,
  previewSeconds: 13.9,
  media: {
    preview: "/media/preview.mp4",
    thumbnail: "/media/thumbnail.png",
    scene: "/media/scene.png",
  },
  qc: {
    passed: true,
    freezeEvents: 0,
    silenceEvents: 0,
    loudnessI: -16.19,
    truePeak: -1.66,
  },
  services: [
    { name: "Higgsfield soul_cinematic", detail: "Szenen-Still" },
    { name: "Higgsfield seedance_2_5", detail: "5s Loop, omni_reference" },
    { name: "Epidemic Sound", detail: "Regen + Kamin-SFX" },
    { name: "FFmpeg", detail: "xfade-Preview, Loudnorm, QC" },
  ],
  continueCommand: "sleep-video continue --run runs/regen-kamin-20261201-224807 --yes",
  startCommand: 'sleep-video start --topic "Regen & Kamin" --minutes 60',
} as const;
