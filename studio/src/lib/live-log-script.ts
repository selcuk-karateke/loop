import type { PipelineStepValue } from "@/lib/pipeline";

export const JOB_PHASES = [
  "Prompt packen",
  "Seedance starten",
  "Frames rendern",
  "Draft zusammenbauen",
] as const;

export type JobPhase = (typeof JOB_PHASES)[number];

export type LogStream = "cmd" | "stdout" | "stderr" | "meta";

export type ScriptedLogEvent = {
  /** Delay after previous event (ms). */
  delayMs: number;
  stream: LogStream;
  text: string;
  phaseIndex: number;
  /** When set, becomes the "active command" shown in Job Progress. */
  activeCommand?: string;
  /** Optional progress override 0–100. */
  percent?: number;
};

const RUN_ID = "run_demo_04f2";
const RUN_DIR = `runs/${RUN_ID}`;

/** Realistic Loop-style command stream for the demo (no real backend). */
export function buildLiveLogScript(
  step: PipelineStepValue
): ScriptedLogEvent[] {
  if (step === "draft") {
    return [
      {
        delayMs: 0,
        stream: "meta",
        text: `# simulate draft job · ${RUN_ID} (no backend attached)`,
        phaseIndex: 0,
        percent: 2,
      },
      {
        delayMs: 200,
        stream: "cmd",
        text: `mkdir -p ${RUN_DIR}/{meta,raw,preview} && ls -la ${RUN_DIR}`,
        phaseIndex: 0,
        activeCommand: `mkdir -p ${RUN_DIR}/{meta,raw,preview}`,
        percent: 5,
      },
      {
        delayMs: 350,
        stream: "stdout",
        text: `drwxr-xr-x  meta/\ndrwxr-xr-x  raw/\ndrwxr-xr-x  preview/`,
        phaseIndex: 0,
      },
      {
        delayMs: 400,
        stream: "cmd",
        text:
          `curl -sS https://openrouter.ai/api/v1/chat/completions \\\n` +
          `  -H "Authorization: Bearer $OPENROUTER_API_KEY" \\\n` +
          `  -H "Content-Type: application/json" \\\n` +
          `  -d '{"model":"anthropic/claude-sonnet-4","messages":[{"role":"user","content":"Pack Seedance prompt for sleep-video: ocean bioluminescence, 9:16, 30s"}]}'`,
        phaseIndex: 0,
        activeCommand:
          "curl https://openrouter.ai/api/v1/chat/completions -d model=anthropic/claude-sonnet-4",
        percent: 12,
      },
      {
        delayMs: 700,
        stream: "stdout",
        text:
          `HTTP/2 200\n` +
          `{"id":"gen-04f2a","model":"anthropic/claude-sonnet-4","choices":[{"message":{"content":"Cinematic night beach, bioluminescent waves, slow dolly, soft blue-green, 9:16…"}}]}`,
        phaseIndex: 0,
        percent: 18,
      },
      {
        delayMs: 300,
        stream: "cmd",
        text: `python -c 'import json,pathlib; pathlib.Path("${RUN_DIR}/meta/seedance_prompt.json").write_text(json.dumps({"prompt":"…"},indent=2))'`,
        phaseIndex: 0,
        activeCommand: `write ${RUN_DIR}/meta/seedance_prompt.json`,
        percent: 22,
      },
      {
        delayMs: 250,
        stream: "stdout",
        text: `wrote ${RUN_DIR}/meta/seedance_prompt.json (412 bytes)`,
        phaseIndex: 0,
        percent: 24,
      },
      {
        delayMs: 400,
        stream: "cmd",
        text:
          `curl -sS https://platform.higgsfield.ai/v1/generations \\\n` +
          `  -H "Authorization: Bearer $HIGGSFIELD_API_KEY" \\\n` +
          `  -H "Content-Type: application/json" \\\n` +
          `  -d '{"model":"seedance_2_5","aspect_ratio":"9:16","duration_sec":30,"prompt_file":"${RUN_DIR}/meta/seedance_prompt.json"}'`,
        phaseIndex: 1,
        activeCommand:
          "curl https://platform.higgsfield.ai/v1/generations model=seedance_2_5",
        percent: 30,
      },
      {
        delayMs: 800,
        stream: "stdout",
        text: `{"job_id":"hf_job_8c21","status":"queued","eta_sec":42}`,
        phaseIndex: 1,
        percent: 34,
      },
      {
        delayMs: 500,
        stream: "cmd",
        text: `curl -sS https://platform.higgsfield.ai/v1/generations/hf_job_8c21 -H "Authorization: Bearer $HIGGSFIELD_API_KEY"`,
        phaseIndex: 1,
        activeCommand: "curl …/generations/hf_job_8c21 (poll)",
        percent: 40,
      },
      {
        delayMs: 700,
        stream: "stdout",
        text: `{"job_id":"hf_job_8c21","status":"running","progress":0.41}`,
        phaseIndex: 1,
        percent: 45,
      },
      {
        delayMs: 900,
        stream: "stdout",
        text: `{"job_id":"hf_job_8c21","status":"running","progress":0.73}`,
        phaseIndex: 2,
        activeCommand: "higgsfield poll · frames rendering",
        percent: 55,
      },
      {
        delayMs: 800,
        stream: "stdout",
        text: `{"job_id":"hf_job_8c21","status":"succeeded","assets":[{"url":"https://cdn.higgsfield.ai/…/loop.mp4","bytes":18432044}]}`,
        phaseIndex: 2,
        percent: 62,
      },
      {
        delayMs: 350,
        stream: "cmd",
        text:
          `curl -L "https://cdn.higgsfield.ai/…/loop.mp4" -o ${RUN_DIR}/raw/loop.mp4 \\\n` +
          `  && ls -lh ${RUN_DIR}/raw/loop.mp4`,
        phaseIndex: 2,
        activeCommand: `curl -L … -o ${RUN_DIR}/raw/loop.mp4`,
        percent: 68,
      },
      {
        delayMs: 600,
        stream: "stdout",
        text: `-rw-r--r--  18M  ${RUN_DIR}/raw/loop.mp4`,
        phaseIndex: 2,
        percent: 72,
      },
      {
        delayMs: 400,
        stream: "cmd",
        text:
          `ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 ${RUN_DIR}/raw/loop.mp4`,
        phaseIndex: 3,
        activeCommand: `ffprobe ${RUN_DIR}/raw/loop.mp4`,
        percent: 76,
      },
      {
        delayMs: 350,
        stream: "stdout",
        text: `30.041000`,
        phaseIndex: 3,
      },
      {
        delayMs: 400,
        stream: "cmd",
        text:
          `ffmpeg -y -i ${RUN_DIR}/raw/loop.mp4 -i ${RUN_DIR}/raw/ambient.wav \\\n` +
          `  -filter_complex "[1:a]volume=0.55[a];[0:a][a]amix=inputs=2:duration=first[aout]" \\\n` +
          `  -map 0:v -map "[aout]" -c:v libx264 -preset veryfast -crf 20 -c:a aac -b:a 192k \\\n` +
          `  -movflags +faststart ${RUN_DIR}/preview/draft_30s.mp4`,
        phaseIndex: 3,
        activeCommand: `ffmpeg -i loop.mp4 -i ambient.wav → preview/draft_30s.mp4`,
        percent: 82,
      },
      {
        delayMs: 500,
        stream: "stderr",
        text: `ffmpeg version 6.1.1 Copyright (c) 2000-2023 the FFmpeg developers`,
        phaseIndex: 3,
      },
      {
        delayMs: 400,
        stream: "stderr",
        text: `frame=  180 fps= 42 q=20.0 size=    4096kB time=00:00:07.50 bitrate=4472.1kbits/s`,
        phaseIndex: 3,
        percent: 88,
      },
      {
        delayMs: 500,
        stream: "stderr",
        text: `frame=  540 fps= 48 q=20.0 size=   11264kB time=00:00:22.50 bitrate=4096.4kbits/s`,
        phaseIndex: 3,
        percent: 94,
      },
      {
        delayMs: 450,
        stream: "stderr",
        text: `frame=  721 fps= 51 q=-1.0 Lsize=   14820kB time=00:00:30.04 bitrate=4042.2kbits/s`,
        phaseIndex: 3,
        percent: 98,
      },
      {
        delayMs: 300,
        stream: "stdout",
        text: `exit 0 · wrote ${RUN_DIR}/preview/draft_30s.mp4 (14.5 MB)`,
        phaseIndex: 3,
        activeCommand: `done · ${RUN_DIR}/preview/draft_30s.mp4`,
        percent: 100,
      },
    ];
  }

  if (step === "final") {
    return [
      {
        delayMs: 0,
        stream: "meta",
        text: `# simulate final mix · ${RUN_ID}`,
        phaseIndex: 3,
        percent: 5,
      },
      {
        delayMs: 250,
        stream: "cmd",
        text: `ls -lh ${RUN_DIR}/raw/loop.mp4 ${RUN_DIR}/raw/voice.wav ${RUN_DIR}/raw/ambient.wav`,
        phaseIndex: 3,
        activeCommand: `ls ${RUN_DIR}/raw/*`,
        percent: 12,
      },
      {
        delayMs: 400,
        stream: "stdout",
        text:
          `-rw-r--r--  18M loop.mp4\n` +
          `-rw-r--r-- 2.1M voice.wav\n` +
          `-rw-r--r-- 4.8M ambient.wav`,
        phaseIndex: 3,
      },
      {
        delayMs: 350,
        stream: "cmd",
        text:
          `ffmpeg -y -i ${RUN_DIR}/raw/loop.mp4 -i ${RUN_DIR}/raw/voice.wav -i ${RUN_DIR}/raw/ambient.wav \\\n` +
          `  -filter_complex "[1:a]volume=1.0[v];[2:a]volume=0.35[a];[v][a]amix=inputs=2:duration=longest[aout]" \\\n` +
          `  -map 0:v -map "[aout]" -c:v libx264 -pix_fmt yuv420p -s 1080x1920 -r 30 -crf 18 -c:a aac -b:a 256k \\\n` +
          `  -movflags +faststart ${RUN_DIR}/out/final_1080p.mp4`,
        phaseIndex: 3,
        activeCommand: `ffmpeg → ${RUN_DIR}/out/final_1080p.mp4`,
        percent: 35,
      },
      {
        delayMs: 500,
        stream: "stderr",
        text: `Input #0, mov, from '${RUN_DIR}/raw/loop.mp4': Duration: 00:00:30.04`,
        phaseIndex: 3,
        percent: 42,
      },
      {
        delayMs: 600,
        stream: "stderr",
        text: `frame=  360 fps= 28 q=18.0 size=    8192kB time=00:00:12.00 bitrate=5592.4kbits/s`,
        phaseIndex: 3,
        percent: 58,
      },
      {
        delayMs: 700,
        stream: "stderr",
        text: `frame=  720 fps= 30 q=-1.0 Lsize=   22140kB time=00:00:30.00 bitrate=6048.1kbits/s`,
        phaseIndex: 3,
        percent: 88,
      },
      {
        delayMs: 300,
        stream: "cmd",
        text: `ffprobe -hide_banner ${RUN_DIR}/out/final_1080p.mp4 | head -n 12`,
        phaseIndex: 3,
        activeCommand: `ffprobe ${RUN_DIR}/out/final_1080p.mp4`,
        percent: 94,
      },
      {
        delayMs: 450,
        stream: "stderr",
        text:
          `Stream #0:0: Video: h264, yuv420p, 1080x1920, 30 fps\n` +
          `Stream #0:1: Audio: aac, 48000 Hz, stereo, 256 kb/s`,
        phaseIndex: 3,
        percent: 98,
      },
      {
        delayMs: 250,
        stream: "stdout",
        text: `exit 0 · final ready (${RUN_DIR}/out/final_1080p.mp4)`,
        phaseIndex: 3,
        activeCommand: `done · final_1080p.mp4`,
        percent: 100,
      },
    ];
  }

  // Short completing script for non-render steps (Thema → Audio, Upload).
  return [
    {
      delayMs: 0,
      stream: "meta",
      text: `# simulate step=${step} · ${RUN_ID}`,
      phaseIndex: 0,
      percent: 8,
    },
    {
      delayMs: 280,
      stream: "cmd",
      text: `echo "prepare ${step}" && touch ${RUN_DIR}/meta/${step}.ok`,
      phaseIndex: 0,
      activeCommand: `prepare · ${step}`,
      percent: 35,
    },
    {
      delayMs: 400,
      stream: "stdout",
      text: `ok · ${step} marked ready`,
      phaseIndex: 1,
      percent: 70,
    },
    {
      delayMs: 350,
      stream: "meta",
      text: `# done · step=${step} · continue pipeline`,
      phaseIndex: 3,
      activeCommand: `done · ${step}`,
      percent: 100,
    },
  ];
}
