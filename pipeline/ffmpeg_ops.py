from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


class FFmpegError(RuntimeError):
    pass


ProgressCb = Callable[[float, float | None], None]

# YouTube-oriented 1080p encode defaults (SDR ambient @ 24fps).
ENCODE_CRF_1080 = 18
ENCODE_PRESET_1080 = "slow"
ENCODE_PROFILE_1080 = "high"
ENCODE_LEVEL_1080 = "4.1"
# Soft seams for ambient loops (0.5s was too abrupt).
DEFAULT_XFADE_SECONDS = 1.5
DEFAULT_DRAFT_XFADE_SECONDS = 1.0
SEAM_QC_XFADE_SECONDS = 0.4


def libx264_1080_args(
    *,
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
) -> list[str]:
    """Shared H.264 args for 1080p units / xfade re-encodes."""
    return [
        "-c:v",
        "libx264",
        "-preset",
        preset or ENCODE_PRESET_1080,
        "-profile:v",
        ENCODE_PROFILE_1080,
        "-level",
        ENCODE_LEVEL_1080,
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(int(crf)),
        "-movflags",
        "+faststart",
    ]


def video_stream_size(path: Path) -> tuple[int | None, int | None]:
    """Return (width, height) of the first video stream, if any."""
    info = probe(path)
    for stream in info.get("streams") or []:
        if stream.get("codec_type") == "video":
            w = int(stream.get("width") or 0) or None
            h = int(stream.get("height") or 0) or None
            return w, h
    return None, None


def is_sub_1080_source(path: Path) -> bool:
    """True when source is clearly below native 1080p (upscale risk)."""
    _w, h = video_stream_size(path)
    return h is not None and h < 900


def require_ffmpeg() -> tuple[str, str]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise FFmpegError("ffmpeg/ffprobe not found on PATH")
    return ffmpeg, ffprobe


def run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise FFmpegError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-4000:]}"
        )
    return proc


def run_with_progress(
    cmd: list[str],
    *,
    duration_seconds: float | None = None,
    on_progress: ProgressCb | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """
    Run ffmpeg with -progress pipe:1 and report out_time seconds via on_progress.
    Callers should not already include -progress / -nostats.

    stderr is drained on a side thread so a full pipe buffer cannot deadlock
    ffmpeg while we only read stdout progress lines.
    """
    if on_progress is None:
        return run(cmd, check=check)

    # Insert progress flags before the output path (last arg).
    if len(cmd) < 2:
        raise FFmpegError("ffmpeg command too short")
    out = cmd[-1]
    head = cmd[:-1]
    progressive = head + ["-progress", "pipe:1", "-nostats", out]

    proc = subprocess.Popen(
        progressive,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    assert proc.stderr is not None

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        try:
            while True:
                chunk = proc.stderr.read(4096)
                if not chunk:
                    break
                stderr_chunks.append(chunk)
        except Exception:  # noqa: BLE001 — drain must not raise into encode path
            pass

    drain = threading.Thread(target=_drain_stderr, name="ffmpeg-stderr-drain", daemon=True)
    drain.start()

    last_emit = 0.0
    done_s = 0.0
    try:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms="):
                raw = line.split("=", 1)[1].strip()
                try:
                    done_s = max(0.0, int(raw) / 1_000_000.0)
                except ValueError:
                    continue
            elif line.startswith("out_time="):
                # HH:MM:SS.micro
                raw = line.split("=", 1)[1].strip()
                parts = raw.split(":")
                try:
                    if len(parts) == 3:
                        h, m, s = parts
                        done_s = int(h) * 3600 + int(m) * 60 + float(s)
                except ValueError:
                    continue
            else:
                continue
            now = time.monotonic()
            if now - last_emit < 1.5 and (
                duration_seconds is None or done_s < duration_seconds - 0.5
            ):
                continue
            last_emit = now
            try:
                on_progress(done_s, duration_seconds)
            except Exception:  # noqa: BLE001 — progress must never break encode
                pass
        code = proc.wait()
        drain.join(timeout=5.0)
        stderr = "".join(stderr_chunks)
    except Exception:
        proc.kill()
        drain.join(timeout=2.0)
        raise

    if check and code != 0:
        raise FFmpegError(
            f"Command failed ({code}): {' '.join(progressive)}\n{stderr[-4000:]}"
        )
    if duration_seconds is not None:
        try:
            on_progress(float(duration_seconds), float(duration_seconds))
        except Exception:  # noqa: BLE001
            pass
    return subprocess.CompletedProcess(progressive, code, "", stderr)


def probe(path: Path) -> dict[str, Any]:
    _, ffprobe = require_ffmpeg()
    proc = run(
        [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    return json.loads(proc.stdout)


def media_duration(path: Path) -> float:
    info = probe(path)
    if "format" in info and info["format"].get("duration"):
        return float(info["format"]["duration"])
    for stream in info.get("streams", []):
        if stream.get("duration"):
            return float(stream["duration"])
    raise FFmpegError(f"Could not read duration for {path}")


def mix_ambient_audio(
    *,
    sources: list[tuple[Path, float]],
    out_path: Path,
    duration_seconds: float,
    target_lufs: float = -16.0,
    true_peak_db: float = -1.5,
    on_progress: ProgressCb | None = None,
) -> Path:
    """Loop and mix multiple SFX beds, crossfade seams, loudnorm."""
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not sources:
        raise FFmpegError("No audio sources to mix")

    cmd: list[str] = [ffmpeg, "-y"]
    filter_parts: list[str] = []
    mixed_labels: list[str] = []

    for idx, (src, gain_db) in enumerate(sources):
        cmd += ["-stream_loop", "-1", "-i", str(src)]
        # Soft edges + gain; trim later after amix
        filter_parts.append(
            f"[{idx}:a]volume={gain_db}dB,afade=t=in:st=0:d=0.5[a{idx}]"
        )
        mixed_labels.append(f"[a{idx}]")

    n = len(sources)
    filter_parts.append(
        f"{''.join(mixed_labels)}amix=inputs={n}:duration=longest:dropout_transition=2,"
        f"atrim=0:{duration_seconds},"
        f"afade=t=in:st=0:d=1,"
        f"afade=t=out:st={max(0.0, duration_seconds - 1.5)}:d=1.5,"
        f"loudnorm=I={target_lufs}:TP={true_peak_db}:LRA=11[outa]"
    )

    cmd += [
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[outa]",
        "-c:a",
        "pcm_s16le",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(out_path),
    ]
    run_with_progress(
        cmd,
        duration_seconds=float(duration_seconds),
        on_progress=on_progress,
    )
    return out_path


def build_looped_video(
    *,
    loop_clip: Path,
    audio_bed: Path,
    out_path: Path,
    loops: int,
    width: int = 854,
    height: int = 480,
    crf: int = 20,
) -> Path:
    """Concatenate the short clip N times and mux the ambient bed."""
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    clip_dur = media_duration(loop_clip)
    total = clip_dur * loops

    # Build concat list
    list_path = out_path.with_suffix(".concat.txt")
    list_path.write_text(
        "".join(f"file '{loop_clip.resolve()}'\n" for _ in range(loops)),
        encoding="utf-8",
    )

    # Crossfade between consecutive copies to hide hard cuts when possible.
    # For preview we keep simple concat + short video fade at ends; seam QC
    # still flags freezes/jumps via freezedetect.
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_path),
        "-i",
        str(audio_bed),
        "-t",
        f"{total:.3f}",
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps=24,"
        f"fade=t=in:st=0:d=0.4,fade=t=out:st={max(0.0, total - 0.6):.3f}:d=0.6",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(crf),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    run(cmd)
    list_path.unlink(missing_ok=True)
    return out_path


def build_xfade_loop_preview(
    *,
    loop_clip: Path,
    audio_bed: Path,
    out_path: Path,
    repeats: int = 3,
    xfade_seconds: float = DEFAULT_DRAFT_XFADE_SECONDS,
    width: int = 854,
    height: int = 480,
    crf: int = 20,
    transition: str = "fade",
) -> Path:
    """
    Build a short preview that plays the loop with xfade seams so the
    transition is visible at least twice (repeats=3 → 2 seams).

    Default 854×480 matches Seedance draft:true — do not upscale to 720p.
    transition=fadeblack makes seams obvious for QC without ghosting overlays.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if repeats < 2:
        raise FFmpegError("repeats must be >= 2 to show a loop transition")
    # Even dimensions required for yuv420p
    width = int(width) - (int(width) % 2)
    height = int(height) - (int(height) % 2)
    allowed = {
        "fade",
        "fadeblack",
        "fadewhite",
        "dissolve",
        "smoothleft",
        "smoothright",
    }
    if transition not in allowed:
        transition = "fade"

    clip_dur = media_duration(loop_clip)
    if clip_dur <= xfade_seconds + 0.2:
        # Fall back to hard concat if clip is too short for xfade
        return build_looped_video(
            loop_clip=loop_clip,
            audio_bed=audio_bed,
            out_path=out_path,
            loops=repeats,
            width=width,
            height=height,
            crf=crf,
        )

    cmd: list[str] = [ffmpeg, "-y"]
    for _ in range(repeats):
        cmd += ["-i", str(loop_clip)]
    cmd += ["-i", str(audio_bed)]

    # Scale each video input first (downscale OK; avoid inventing 720p detail)
    filters: list[str] = []
    for i in range(repeats):
        filters.append(
            f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
        )

    current = "v0"
    offset = clip_dur - xfade_seconds
    for i in range(1, repeats):
        out_label = f"vx{i}"
        filters.append(
            f"[{current}][v{i}]xfade=transition={transition}:duration={xfade_seconds}:offset={offset:.3f}[{out_label}]"
        )
        current = out_label
        offset += clip_dur - xfade_seconds

    total = clip_dur * repeats - xfade_seconds * (repeats - 1)
    audio_idx = repeats
    filters.append(
        f"[{audio_idx}:a]atrim=0:{total:.3f},afade=t=in:st=0:d=0.5,"
        f"afade=t=out:st={max(0.0, total - 0.8):.3f}:d=0.8[aout]"
    )

    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        f"[{current}]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(crf),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    run(cmd)
    return out_path


# First/last frame must stay visually close for a closed Seedance loop.
LOOP_ENDPOINT_MIN_SSIM = 0.82


def compare_loop_endpoints(
    video: Path,
    *,
    work_dir: Path | None = None,
    min_ssim: float = LOOP_ENDPOINT_MIN_SSIM,
) -> dict[str, Any]:
    """
    Compare first vs last frame of a clip (SSIM).
    Loop-fähig = frames visually comparable (ssim_all >= min_ssim).
    """
    ffmpeg, _ = require_ffmpeg()
    video = Path(video)
    if not video.exists():
        raise FFmpegError(f"Video fehlt für Loop-Endpunkt-Check: {video}")

    work = Path(work_dir) if work_dir else video.parent / "_loop_endpoint_qc"
    work.mkdir(parents=True, exist_ok=True)
    first = work / "frame_first.png"
    last = work / "frame_last.png"
    for stale in (first, last):
        if stale.exists():
            try:
                stale.unlink()
            except OSError:
                pass

    def _grab_frame(*, seek: float | None, out: Path) -> subprocess.CompletedProcess[str]:
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        if seek is not None and seek > 0:
            cmd += ["-ss", f"{seek:.3f}"]
        cmd += [
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-update",
            "1",
            str(out),
        ]
        return run(cmd, check=False)

    first_proc = _grab_frame(seek=None, out=first)
    try:
        dur = media_duration(video)
    except FFmpegError:
        dur = 0.0
    # Seek slightly before end so the last encoded frame is readable.
    end_seek = max(0.0, float(dur) - 0.05) if dur > 0.1 else None
    last_proc = _grab_frame(seek=end_seek, out=last)
    if not last.exists():
        # Fallback for tiny/odd clips: reverse → first frame of reversed stream.
        last_proc = run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video),
                "-vf",
                "reverse",
                "-frames:v",
                "1",
                "-update",
                "1",
                str(last),
            ],
            check=False,
        )
    if not first.exists() or not last.exists():
        err = (first_proc.stderr or "")[-400:] + " | " + (last_proc.stderr or "")[-400:]
        return {
            "path": str(video),
            "passed": False,
            "ssim_all": None,
            "min_ssim": float(min_ssim),
            "first_frame": str(first) if first.exists() else None,
            "last_frame": str(last) if last.exists() else None,
            "message": (
                "Loop-Endpunkt-Check: erster/letzter Frame konnte nicht "
                f"extrahiert werden. {err.strip()}"
            ),
        }

    ssim_proc = run(
        [
            ffmpeg,
            "-i",
            str(first),
            "-i",
            str(last),
            "-lavfi",
            "ssim",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    ssim_all: float | None = None
    for line in (ssim_proc.stderr or "").splitlines():
        # e.g. "SSIM Y:0.98 U:0.97 V:0.97 All:0.98 (...)"
        if "SSIM" in line and "All:" in line:
            try:
                token = line.split("All:", 1)[1].strip().split()[0]
                ssim_all = float(token.rstrip(",)"))
            except (IndexError, ValueError):
                ssim_all = None
            break

    ok = ssim_all is not None and ssim_all >= float(min_ssim)
    if ssim_all is None:
        message = (
            "Loop-Endpunkt-Check: SSIM nicht lesbar — "
            "erster und letzter Frame nicht vergleichbar."
        )
    elif ok:
        message = (
            f"Loop-Endpunkt ok (SSIM All={ssim_all:.4f} ≥ {float(min_ssim):.2f})."
        )
    else:
        message = (
            f"Loop-Endpunkt verletzt: erster und letzter Frame weichen ab "
            f"(SSIM All={ssim_all:.4f} < {float(min_ssim):.2f}) — "
            "Clip ist nicht nahtlos in sich selbst."
        )
    return {
        "path": str(video),
        "passed": ok,
        "ssim_all": ssim_all,
        "min_ssim": float(min_ssim),
        "first_frame": str(first),
        "last_frame": str(last),
        "message": message,
    }


def qc_preview(path: Path) -> dict[str, Any]:
    """Detect freezes and silence; return a pass/fail report."""
    ffmpeg, _ = require_ffmpeg()
    info = probe(path)
    duration = float(info.get("format", {}).get("duration", 0))
    has_video = any(s.get("codec_type") == "video" for s in info.get("streams", []))
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))

    freeze = run(
        [
            ffmpeg,
            "-i",
            str(path),
            "-vf",
            "freezedetect=n=0.003:d=0.8",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    silence = run(
        [
            ffmpeg,
            "-i",
            str(path),
            "-af",
            "silencedetect=n=-50dB:d=1.0",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    loud = run(
        [
            ffmpeg,
            "-i",
            str(path),
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )

    freeze_hits = [
        line for line in freeze.stderr.splitlines() if "lavfi.freezedetect.freeze_start" in line
    ]
    silence_hits = [
        line for line in silence.stderr.splitlines() if "silence_start" in line
    ]

    # Parse loudnorm JSON blob from stderr
    loudness: dict[str, Any] = {}
    if "{" in loud.stderr:
        blob = loud.stderr[loud.stderr.rfind("{") : loud.stderr.rfind("}") + 1]
        try:
            loudness = json.loads(blob)
        except json.JSONDecodeError:
            loudness = {"raw": blob[:500]}

    # Sleep ambience often has near-static frames; freeze detect is advisory.
    # Fail only on missing streams / zero duration / total silence.
    passed = has_video and has_audio and duration > 1.0 and len(silence_hits) < 3
    return {
        "path": str(path),
        "duration_seconds": duration,
        "has_video": has_video,
        "has_audio": has_audio,
        "freeze_events": len(freeze_hits),
        "silence_events": len(silence_hits),
        "loudness": loudness,
        "passed": passed,
        "notes": [
            "freezedetect is advisory for ambient sleep loops (near-static frames are expected)",
            "silence_events > 2 usually means the ambient bed failed to mux",
        ],
    }


def has_audio_stream(path: Path) -> bool:
    info = probe(path)
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def extract_audio(path: Path, out_path: Path, *, soften: bool = False) -> Path:
    """Extract audio track from a video/audio file to WAV."""
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not has_audio_stream(path):
        raise FFmpegError(f"No audio stream in {path}")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(path),
        "-vn",
    ]
    if soften:
        # Sleep ambience: kill thud/chop spikes, keep soft rain/crackle body
        cmd += ["-af", _SLEEP_AMBIENCE_AF]
    cmd += [
        "-c:a",
        "pcm_s16le",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(out_path),
    ]
    run(cmd)
    return out_path


# Soft continuous bed — Seedance often emits wood-chop / impact spikes instead
# of gentle crackle; this chain tames transients without inventing new beds.
_SLEEP_AMBIENCE_AF = (
    "highpass=f=90,"
    "lowpass=f=5500,"
    "acompressor=threshold=-22dB:ratio=8:attack=3:release=80:makeup=2,"
    "alimiter=limit=0.65:level=disabled,"
    "afade=t=in:st=0:d=0.15"
)


def soften_sleep_ambience(path: Path, out_path: Path | None = None) -> Path:
    """
    Re-filter an existing ambience WAV so abrupt 'chopping' hits become soft.
    In-place when out_path is None (via temp file).
    """
    ffmpeg, _ = require_ffmpeg()
    src = Path(path)
    if not src.is_file():
        raise FFmpegError(f"Audio fehlt: {src}")
    dest = Path(out_path) if out_path else src.with_suffix(".soft.wav")
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(src),
            "-af",
            _SLEEP_AMBIENCE_AF,
            "-c:a",
            "pcm_s16le",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(dest),
        ]
    )
    if out_path is None:
        dest.replace(src)
        return src
    return dest


def concat_play_twice(clip: Path, out_path: Path) -> Path:
    """Play a clip back-to-back (hard join) so end→start seam is audible/visible."""
    return concat_stream_copy(clip, out_path, times=2)


def build_xfade_repeated_video(
    *,
    loop_clip: Path,
    out_path: Path,
    repeats: int,
    xfade_seconds: float = DEFAULT_XFADE_SECONDS,
    width: int | None = 1920,
    height: int | None = 1080,
    transition: str = "fade",
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
    max_inputs: int = 12,
    on_progress: ProgressCb | None = None,
) -> Path:
    """
    Repeat a Seedance loop with soft xfade seams (video only).
    Creator: first/last frame loop + soft joins — no hard cut.
    Batches when repeats > max_inputs so long targets stay feasible.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if repeats < 1:
        raise FFmpegError("repeats must be >= 1")
    if repeats == 1:
        if width and height:
            if int(width) == 1920 and int(height) == 1080:
                return encode_unit_1080p_video_only(
                    loop_clip, out_path, crf=crf, preset=preset
                )
            return _scale_video_only(
                loop_clip,
                out_path,
                width=width,
                height=height,
                crf=crf,
                preset=preset,
            )
        __import__("shutil").copy2(loop_clip, out_path)
        return out_path

    allowed = {
        "fade",
        "fadeblack",
        "fadewhite",
        "dissolve",
        "smoothleft",
        "smoothright",
    }
    if transition not in allowed:
        transition = "fade"

    clip_dur = media_duration(loop_clip)
    # Approximate output duration for progress (xfade shortens slightly)
    approx_total = max(
        clip_dur,
        repeats * clip_dur - max(0, repeats - 1) * xfade_seconds,
    )
    if clip_dur <= xfade_seconds + 0.2:
        # Too short for xfade — fall back to hard concat of video-only encodes
        unit = out_path.with_name(out_path.stem + "_unit.mp4")
        if width and height:
            if int(width) == 1920 and int(height) == 1080:
                encode_unit_1080p_video_only(
                    loop_clip, unit, crf=crf, preset=preset
                )
            else:
                _scale_video_only(
                    loop_clip,
                    unit,
                    width=width,
                    height=height,
                    crf=crf,
                    preset=preset,
                )
        else:
            __import__("shutil").copy2(loop_clip, unit)
        return concat_stream_copy(unit, out_path, times=repeats)

    # Recursive batching for long chains
    if repeats > max_inputs:
        batch = max_inputs
        parts: list[Path] = []
        remaining = repeats
        idx = 0
        done_repeats = 0
        while remaining > 0:
            n = min(batch, remaining)
            part = out_path.with_name(f"{out_path.stem}_xf{idx}.mp4")

            def _batch_prog(
                done: float,
                _total: float | None,
                *,
                _base=done_repeats,
                _n=n,
                _clip=clip_dur,
            ) -> None:
                if on_progress is None:
                    return
                # Estimate overall seconds from completed repeats + in-batch
                frac = min(1.0, done / max(0.1, _n * _clip))
                overall = (_base + frac * _n) * max(
                    0.1, _clip - xfade_seconds
                )
                try:
                    on_progress(overall, approx_total)
                except Exception:  # noqa: BLE001
                    pass

            build_xfade_repeated_video(
                loop_clip=loop_clip,
                out_path=part,
                repeats=n,
                xfade_seconds=xfade_seconds,
                width=width,
                height=height,
                transition=transition,
                crf=crf,
                preset=preset,
                max_inputs=max_inputs,
                on_progress=_batch_prog if on_progress else None,
            )
            parts.append(part)
            done_repeats += n
            remaining -= n
            idx += 1
            if on_progress is not None:
                try:
                    on_progress(
                        min(approx_total, done_repeats * max(0.1, clip_dur - xfade_seconds)),
                        approx_total,
                    )
                except Exception:  # noqa: BLE001
                    pass
        # Soft-join the batches (each batch is already a file).
        # This re-encode is long — keep progress moving (was stuck at last batch %).
        result = _xfade_file_chain(
            parts,
            out_path,
            xfade_seconds=xfade_seconds,
            transition=transition,
            crf=crf,
            preset=preset,
            on_progress=on_progress,
            progress_total_seconds=approx_total,
        )
        for p in parts:
            p.unlink(missing_ok=True)
        if on_progress is not None:
            try:
                on_progress(approx_total, approx_total)
            except Exception:  # noqa: BLE001
                pass
        return result

    w = int(width) - (int(width) % 2) if width else None
    h = int(height) - (int(height) % 2) if height else None

    cmd: list[str] = [ffmpeg, "-y"]
    for _ in range(repeats):
        cmd += ["-i", str(loop_clip)]

    filters: list[str] = []
    for i in range(repeats):
        if w and h:
            filters.append(
                f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p,"
                f"setpts=PTS-STARTPTS[v{i}]"
            )
        else:
            filters.append(
                f"[{i}:v]fps=24,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
            )

    current = "v0"
    offset = clip_dur - xfade_seconds
    for i in range(1, repeats):
        out_label = f"vx{i}"
        filters.append(
            f"[{current}][v{i}]xfade=transition={transition}:"
            f"duration={xfade_seconds}:offset={offset:.3f}[{out_label}]"
        )
        current = out_label
        offset += clip_dur - xfade_seconds

    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        f"[{current}]",
        "-an",
        *libx264_1080_args(crf=crf, preset=preset),
        str(out_path),
    ]
    run_with_progress(
        cmd,
        duration_seconds=approx_total,
        on_progress=on_progress,
    )
    return out_path


def _scale_video_only(
    loop_clip: Path,
    out_path: Path,
    *,
    width: int,
    height: int,
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
) -> Path:
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w = int(width) - (int(width) % 2)
    h = int(height) - (int(height) % 2)
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(loop_clip),
            "-an",
            "-vf",
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p",
            *libx264_1080_args(crf=crf, preset=preset),
            str(out_path),
        ]
    )
    return out_path


def _xfade_file_chain(
    parts: list[Path],
    out_path: Path,
    *,
    xfade_seconds: float,
    transition: str,
    crf: int,
    preset: str = ENCODE_PRESET_1080,
    on_progress: ProgressCb | None = None,
    progress_total_seconds: float | None = None,
) -> Path:
    """Soft-join already-rendered video-only files with xfade."""
    if not parts:
        raise FFmpegError("no parts to xfade")
    if len(parts) == 1:
        __import__("shutil").copy2(parts[0], out_path)
        return out_path

    ffmpeg, _ = require_ffmpeg()
    n_joins = len(parts) - 1
    total_s = float(
        progress_total_seconds
        if progress_total_seconds and progress_total_seconds > 0
        else sum(media_duration(p) for p in parts)
    )
    current = parts[0]
    tmp_paths: list[Path] = []
    for i, nxt in enumerate(parts[1:], start=1):
        dest = out_path if i == len(parts) - 1 else out_path.with_name(
            f"{out_path.stem}_chain{i}.mp4"
        )
        d0 = media_duration(current)
        d1 = media_duration(nxt)
        join_out = max(d0 + 0.1, d0 + d1 - xfade_seconds)
        if d0 <= xfade_seconds + 0.2:
            # Degenerate — hard concat fallback for this pair
            list_path = dest.with_suffix(".concat.txt")
            list_path.write_text(
                f"file '{current.resolve()}'\nfile '{nxt.resolve()}'\n",
                encoding="utf-8",
            )
            run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(list_path),
                    "-c",
                    "copy",
                    str(dest),
                ]
            )
            list_path.unlink(missing_ok=True)
        else:
            offset = d0 - xfade_seconds

            def _join_prog(
                done: float,
                _tot: float | None,
                *,
                _i=i,
                _join_out=join_out,
            ) -> None:
                if on_progress is None:
                    return
                # Batches already ~90%; map chain joins across the last 10%
                join_frac = min(1.0, done / max(0.1, _join_out))
                overall_frac = 0.9 + 0.1 * ((_i - 1 + join_frac) / max(1, n_joins))
                try:
                    on_progress(total_s * overall_frac, total_s)
                except Exception:  # noqa: BLE001
                    pass

            if on_progress is not None:
                try:
                    on_progress(total_s * (0.9 + 0.1 * ((i - 1) / max(1, n_joins))), total_s)
                except Exception:  # noqa: BLE001
                    pass
            run_with_progress(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(current),
                    "-i",
                    str(nxt),
                    "-filter_complex",
                    f"[0:v][1:v]xfade=transition={transition}:"
                    f"duration={xfade_seconds}:offset={offset:.3f}[v]",
                    "-map",
                    "[v]",
                    "-an",
                    *libx264_1080_args(crf=crf, preset=preset),
                    str(dest),
                ],
                duration_seconds=join_out,
                on_progress=_join_prog if on_progress else None,
            )
        if current not in parts and current != dest:
            tmp_paths.append(current)
        current = dest
    for p in tmp_paths:
        p.unlink(missing_ok=True)
    return out_path


def concat_stream_copy(clip: Path, out_path: Path, *, times: int) -> Path:
    """
    Repeat a finished short clip N times without re-encoding (video+audio copy).
    Prefer this for extending an already-clean 1080p unit.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if times < 1:
        raise FFmpegError("times must be >= 1")
    list_path = out_path.with_suffix(".concat.txt")
    list_path.write_text(
        "".join(f"file '{clip.resolve()}'\n" for _ in range(times)),
        encoding="utf-8",
    )
    run(
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-c",
            "copy",
            str(out_path),
        ]
    )
    list_path.unlink(missing_ok=True)
    return out_path


def encode_unit_1080p_video_only(
    loop_clip: Path,
    out_path: Path,
    *,
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
) -> Path:
    """One-time 1080p video encode of the short loop (no audio) for later stream-copy.

    Prefer a native Higgsfield finalize (`raw/loop_1080p.mp4`) as input.
    Scaling a 480p draft is a fallback — sharper when source is already 1080.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scale_filter = (
        "scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,"
        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p"
    )
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(loop_clip),
            "-an",
            "-vf",
            scale_filter,
            *libx264_1080_args(crf=crf, preset=preset),
            str(out_path),
        ]
    )
    return out_path


def ken_burns_from_still(
    still: Path,
    out_path: Path,
    *,
    duration_seconds: float = 5.0,
    width: int = 1920,
    height: int = 1080,
    zoom_end: float = 1.03,
    pan: str = "center",
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
    fps: int = 24,
) -> Path:
    """
    Subtle Ken Burns / push-in from a still (4× upscale before zoompan).
    pan: center | left | up — slight drift for scene variation.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(round(float(duration_seconds) * fps)))
    z_end = max(1.01, min(1.08, float(zoom_end)))
    # zoom progresses from 1.0 → z_end over the clip
    z_expr = f"min({z_end:.5f},1+{(z_end - 1.0) / max(frames - 1, 1):.8f}*on)"
    pan_key = (pan or "center").strip().lower()
    denom = max(frames - 1, 1)
    if pan_key == "left":
        x_expr = f"iw/2-(iw/zoom/2)-(iw*0.02*(on/{denom}))"
        y_expr = "ih/2-(ih/zoom/2)"
    elif pan_key == "up":
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"ih/2-(ih/zoom/2)-(ih*0.015*(on/{denom}))"
    else:
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    w = int(width) - (int(width) % 2)
    h = int(height) - (int(height) % 2)
    vf = (
        f"scale=iw*4:ih*4,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={frames}:s={w}x{h}:fps={fps},"
        f"format=yuv420p"
    )
    run(
        [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-i",
            str(still),
            "-t",
            f"{float(duration_seconds):.3f}",
            "-an",
            "-vf",
            vf,
            *libx264_1080_args(crf=crf, preset=preset),
            str(out_path),
        ]
    )
    return out_path


def apply_subtle_push_in(
    clip: Path,
    out_path: Path,
    *,
    zoom_end: float = 1.03,
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
    width: int = 1920,
    height: int = 1080,
    fps: int = 24,
) -> Path:
    """Re-encode a short clip with a gentle push-in (static-loop rescue)."""
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.5, media_duration(clip))
    frames = max(1, int(round(dur * fps)))
    z_end = max(1.01, min(1.06, float(zoom_end)))
    z_expr = f"min({z_end:.5f},1+{(z_end - 1.0) / max(frames - 1, 1):.8f}*on)"
    w = int(width) - (int(width) % 2)
    h = int(height) - (int(height) % 2)
    vf = (
        f"scale=iw*4:ih*4,"
        f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={w}x{h}:fps={fps},"
        f"format=yuv420p"
    )
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(clip),
            "-an",
            "-vf",
            vf,
            *libx264_1080_args(crf=crf, preset=preset),
            str(out_path),
        ]
    )
    return out_path


def build_xfade_clip_sequence(
    clips: list[Path],
    out_path: Path,
    *,
    xfade_seconds: float = DEFAULT_XFADE_SECONDS,
    transition: str = "fade",
    crf: int = ENCODE_CRF_1080,
    preset: str = ENCODE_PRESET_1080,
    on_progress: ProgressCb | None = None,
) -> Path:
    """Soft-join an ordered list of already-encoded clips with xfade."""
    if not clips:
        raise FFmpegError("no clips to xfade")
    if len(clips) == 1:
        __import__("shutil").copy2(clips[0], out_path)
        return out_path
    approx = sum(media_duration(c) for c in clips) - xfade_seconds * (len(clips) - 1)
    return _xfade_file_chain(
        clips,
        out_path,
        xfade_seconds=xfade_seconds,
        transition=transition,
        crf=crf,
        preset=preset,
        on_progress=on_progress,
        progress_total_seconds=max(0.1, approx),
    )


def clip_looks_static(path: Path, *, min_freeze_hits: int = 2) -> bool:
    """Heuristic: many freezedetect hits → treat as too static for ambient."""
    ffmpeg, _ = require_ffmpeg()
    freeze = run(
        [
            ffmpeg,
            "-i",
            str(path),
            "-vf",
            "freezedetect=n=0.002:d=0.6",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    hits = [
        line
        for line in freeze.stderr.splitlines()
        if "lavfi.freezedetect.freeze_start" in line
    ]
    return len(hits) >= min_freeze_hits


def mux_video_copy_with_audio(
    *,
    video: Path,
    audio: Path,
    out_path: Path,
    duration_seconds: float | None = None,
) -> Path:
    """Mux pre-encoded video (stream copy) with a separately looped audio bed."""
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(video),
        "-i",
        str(audio),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    if duration_seconds is not None:
        # Insert -t before output mapping is awkward; use -t after inputs
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(video),
            "-i",
            str(audio),
            "-t",
            f"{duration_seconds:.3f}",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    run(cmd)
    return out_path


def audio_acrossfade_loop(
    src: Path,
    out_path: Path,
    *,
    duration_seconds: float,
    crossfade_seconds: float = 0.8,
) -> Path:
    """
    Loop an audio file to target duration with acrossfade at joins.
    Video xfade must not be used for this — audio needs its own treatment.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    src_dur = media_duration(src)
    if src_dur <= crossfade_seconds + 0.2:
        # Too short for acrossfade — soft loop via stream_loop + atrim
        run(
            [
                ffmpeg,
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(src),
                "-t",
                f"{duration_seconds:.3f}",
                "-af",
                f"afade=t=in:st=0:d=0.3,afade=t=out:st={max(0.0, duration_seconds - 0.5):.3f}:d=0.5",
                "-c:a",
                "pcm_s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(out_path),
            ]
        )
        return out_path

    # Approximate number of segments: target ≈ n*dur - (n-1)*xfade
    n = max(
        2,
        int(
            (duration_seconds + crossfade_seconds) / max(src_dur - crossfade_seconds, 0.1)
        )
        + 1,
    )
    cmd: list[str] = [ffmpeg, "-y"]
    for _ in range(n):
        cmd += ["-i", str(src)]
    filters: list[str] = []
    for i in range(n):
        filters.append(f"[{i}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]")
    current = "a0"
    for i in range(1, n):
        out_label = f"ax{i}"
        filters.append(
            f"[{current}][a{i}]acrossfade=d={crossfade_seconds}:c1=tri:c2=tri[{out_label}]"
        )
        current = out_label
    filters.append(f"[{current}]atrim=0:{duration_seconds:.3f}[outa]")
    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[outa]",
        "-c:a",
        "pcm_s16le",
        str(out_path),
    ]
    run(cmd)
    return out_path


def music_seam_preview(music: Path, out_path: Path, *, edge_seconds: float = 6.0) -> Path:
    """
    Build a short check clip: last N seconds + first N seconds of the music bed
    so the loop join can be auditioned separately from lavfi/loudnorm claims.
    """
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = media_duration(music)
    start_tail = max(0.0, dur - edge_seconds)
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(music),
            "-filter_complex",
            (
                f"[0:a]atrim=start={start_tail:.3f}:end={dur:.3f},asetpts=PTS-STARTPTS[a0];"
                f"[0:a]atrim=start=0:end={edge_seconds:.3f},asetpts=PTS-STARTPTS[a1];"
                f"[a0][a1]concat=n=2:v=0:a=1[outa]"
            ),
            "-map",
            "[outa]",
            "-c:a",
            "pcm_s16le",
            str(out_path),
        ]
    )
    return out_path


def extract_thumbnail(video_or_image: Path, out_path: Path) -> Path:
    ffmpeg, _ = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if video_or_image.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(video_or_image),
                "-vf",
                "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2",
                str(out_path),
            ]
        )
    else:
        run(
            [
                ffmpeg,
                "-y",
                "-ss",
                "1",
                "-i",
                str(video_or_image),
                "-frames:v",
                "1",
                "-vf",
                "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2",
                str(out_path),
            ]
        )
    return out_path


def _find_drawtext_font() -> str | None:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for path in candidates:
        p = Path(path)
        if p.is_file():
            # drawtext treats ':' as option sep — escape Windows drive letter
            return str(p.resolve()).replace("\\", "/").replace(":", "\\:")
    return None


def make_thumbnail_variant(
    scene: Path,
    out_path: Path,
    *,
    preset: str = "warm",
    text: str = "",
    warmth: float | None = None,
    contrast: float | None = None,
    saturation: float | None = None,
) -> Path:
    """
    Creator Titelbild-Variante aus dem Szenenbild.

    Presets (visuell unterschiedlich):
      warm     — wärmere Farbtemperatur
      contrast — erhöhter Kontrast
      close    — Crop/Zoom Richtung Bildmitte (nah)

    Text-Overlay nur wenn ``text`` manuell gesetzt (2–4 Wörter) —
    Standard bleibt textfrei; keine Auto-Phrasen.
    """
    _ = (warmth, contrast, saturation)  # legacy kwargs unused
    ffmpeg, _probe = require_ffmpeg()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    key = (preset or "warm").strip().lower()
    if key in ("kontrast", "b", "contrast"):
        filters = [
            "scale=1280:720:force_original_aspect_ratio=decrease",
            "pad=1280:720:(ow-iw)/2:(oh-ih)/2",
            "eq=contrast=1.38:saturation=0.92:brightness=-0.03",
            "colorbalance=rs=0.02:gs=0.0:bs=0.04:rm=0.0:bm=0.03",
        ]
    elif key in ("nah", "close", "c", "zoom"):
        filters = [
            "scale=1920:1080:force_original_aspect_ratio=increase",
            "crop=1280:720",
            "eq=contrast=1.10:saturation=1.08:brightness=0.01",
            "colorbalance=rs=0.04:gs=0.01:bs=-0.02",
        ]
    else:
        filters = [
            "scale=1280:720:force_original_aspect_ratio=decrease",
            "pad=1280:720:(ow-iw)/2:(oh-ih)/2",
            "eq=contrast=1.06:saturation=1.18:brightness=0.05",
            "colorbalance=rs=0.16:gs=0.06:bs=-0.12:rm=0.10:gm=0.03:bm=-0.08",
        ]

    # Optional manual overlay (max ~4 words) — not used by default generate path
    safe = (
        (text or "")
        .strip()
        .replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )
    if safe:
        font = _find_drawtext_font()
        fontfile = f":fontfile='{font}'" if font else ""
        # Yellow underline + bold white caption (manual text only; 1280×720 coords)
        filters.extend(
            [
                "drawbox=x=280:y=620:w=720:h=12:color=0xF5C542@0.95:t=fill",
                (
                    "drawtext="
                    f"text='{safe}'{fontfile}:"
                    "fontsize=84:fontcolor=white:borderw=5:bordercolor=black@0.75:"
                    "x=(w-text_w)/2:y=520"
                ),
            ]
        )

    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(scene),
            "-frames:v",
            "1",
            "-vf",
            ",".join(filters),
            str(out_path),
        ]
    )
    return out_path
