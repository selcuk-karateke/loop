"""YouTube publish-metadata autofix (SEO feedback).

Shared helpers for the existing prepare/publish path — not a separate product
or cron. Keeps calm/topic keywords, pads tags, leads description with keywords,
and appends chapter timestamps for long videos.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# Soft display target (search results); hard API cap remains 100.
TITLE_SOFT_MAX = 70
TITLE_HARD_MAX = 100
DESCRIPTION_KEYWORD_WINDOW = 200
MIN_TAGS = 10
MAX_TAGS = 15

CALM_KEYWORDS: tuple[str, ...] = (
    "schlafen",
    "sleep",
    "entspannen",
    "relax",
    "ruhig",
    "calm",
    "ambient",
    "cozy",
    "white noise",
    "ohne midroll",
    "zum schlafen",
)

_STOPWORDS = frozenset(
    {
        "und",
        "oder",
        "mit",
        "für",
        "fuer",
        "the",
        "and",
        "for",
        "with",
        "a",
        "an",
        "der",
        "die",
        "das",
        "ein",
        "eine",
        "am",
        "im",
        "zum",
        "zur",
        "von",
        "zu",
        "auf",
        "bei",
        "ohne",
        "video",
        "loop",
        "nachtloop",
    }
)

_DEFAULT_TAG_POOL: tuple[str, ...] = (
    "sleep sounds",
    "1 hour",
    "sleep",
    "ambient",
    "relaxation",
    "white noise",
    "rain sounds",
    "fireplace sounds",
    "deep sleep",
    "entspannen",
    "schlafen",
    "ohne midroll",
    "cozy",
    "calm",
    "sleep music",
)


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKC", (text or "").strip()).casefold()
    return (
        s.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def topic_keywords(topic: str, *, limit: int = 8) -> list[str]:
    """Extract searchable tokens from topic / title text."""
    raw = _collapse(topic)
    if not raw:
        return []
    parts = re.split(r"[|/\-–,;:]+", raw)
    tokens: list[str] = []
    seen: set[str] = set()
    for part in parts:
        for tok in re.findall(r"[A-Za-zÄÖÜäöüß0-9]{3,}", part):
            low = tok.casefold()
            if low in _STOPWORDS or low in seen:
                continue
            seen.add(low)
            tokens.append(tok)
            if len(tokens) >= limit:
                return tokens
    return tokens


def _keep_priority(token: str, topic_kw: list[str]) -> int:
    """Higher = keep when shortening. Search-intent tokens outrank brand slogans."""
    f = _fold(token)
    score = 0
    # Duration / intent tokens (VidIQ search shape) — keep first
    if any(
        tip in f
        for tip in (
            "1 hour",
            "2 hours",
            "3 hours",
            "90 min",
            "stunde",
            "hours",
            "zum schlafen",
            "for sleep",
            "sleep sounds",
        )
    ):
        score += 50
    # Midroll promise is description/tag material — low title priority
    if "ohne midroll" in f or f == "ohne midroll":
        score += 2
    for calm in CALM_KEYWORDS:
        cf = _fold(calm)
        if cf and (cf in f or f in cf):
            score += 3
    for kw in topic_kw:
        kf = _fold(kw)
        if kf and (kf in f or f in kf):
            score += 6
    if len(token) <= 24:
        score += 1
    return score


def shorten_youtube_title(
    title: str,
    *,
    topic: str = "",
    soft_max: int = TITLE_SOFT_MAX,
    hard_max: int = TITLE_HARD_MAX,
) -> tuple[str, list[str]]:
    """
    Shorten oversized titles while keeping calm/topic keywords.
    Returns (title, fix notes).
    """
    fixes: list[str] = []
    text = _collapse(title) or "Ambient Loop"
    limit = min(soft_max, hard_max)
    if len(text) <= limit:
        if len(text) > hard_max:
            text = text[:hard_max].rstrip(" |,-")
            fixes.append(f"title_hard_trim:{hard_max}")
        return text, fixes

    topic_kw = topic_keywords(topic or text)
    # Drop lowest-priority pipe segments while preserving left-to-right order.
    if " | " in text:
        parts = [p.strip() for p in text.split("|") if p.strip()]
        # Dedupe identical segments (e.g. topic repeated as scene hint)
        deduped: list[str] = []
        seen_parts: set[str] = set()
        for p in parts:
            key = _fold(p)
            if key in seen_parts:
                continue
            seen_parts.add(key)
            deduped.append(p)
        parts = deduped
        while len(" | ".join(parts)) > limit and len(parts) > 1:
            # Never drop the highest-priority remaining part; drop the weakest.
            drop_i = min(
                range(len(parts)),
                key=lambda i: (_keep_priority(parts[i], topic_kw), -i),
            )
            # Prefer dropping from the right when scores tie (scene before purpose).
            parts.pop(drop_i)
        text = " | ".join(parts)
        if len(text) > limit and parts:
            # Keep the strongest single segment
            best = max(parts, key=lambda p: _keep_priority(p, topic_kw))
            text = best if len(best) <= limit else best[: limit - 1].rstrip() + "…"
        fixes.append("title_shortened_pipe")
    else:
        # Drop trailing clauses after dash / em-dash if still long
        for sep in (" — ", " - ", " – "):
            if sep in text and len(text) > limit:
                left, right = text.split(sep, 1)
                if _keep_priority(left, topic_kw) >= _keep_priority(right, topic_kw):
                    text = left.strip()
                else:
                    text = right.strip()
                fixes.append("title_shortened_clause")
                break
        if len(text) > limit:
            # Prefer ending on a keyword boundary
            cut = text[:limit].rstrip(" |,-")
            for kw in topic_kw + list(CALM_KEYWORDS):
                idx = _fold(cut).rfind(_fold(kw))
                if idx > limit // 3:
                    end = idx + len(kw)
                    if end <= len(cut):
                        cut = cut[:end].rstrip()
                        break
            text = cut
            fixes.append("title_shortened_trim")

    if len(text) > hard_max:
        text = text[:hard_max].rstrip(" |,-")
        fixes.append(f"title_hard_trim:{hard_max}")
    if not text:
        text = (topic_kw[0] if topic_kw else "Ambient Loop")[:hard_max]
    return text, fixes


def _has_chapter_block(description: str) -> bool:
    # YouTube chapters: line starting with 0:00 (optionally 00:00 / 0:00:00)
    return bool(re.search(r"(?m)^0{1,2}:00(?::00)?\b", description or ""))


def format_video_chapters(
    duration_minutes: int,
    *,
    topic: str = "",
) -> str:
    """Build a YouTube chapter block (first stamp must be 0:00)."""
    minutes = max(1, int(duration_minutes or 0))
    topic_s = _collapse(topic) or "Ambient"
    short = topic_s if len(topic_s) <= 48 else topic_s[:45].rstrip() + "…"

    # Spacing: denser for shorter videos, ~30m for long sleep uploads.
    if minutes <= 30:
        step = max(5, minutes // 3 or 5)
    elif minutes <= 90:
        step = 15
    else:
        step = 30

    stamps = [0]
    t = step
    while t < minutes:
        stamps.append(t)
        t += step
    if stamps[-1] != 0 and minutes - stamps[-1] >= max(5, step // 2):
        # ensure last segment isn't tiny; otherwise add near-end marker
        pass
    if len(stamps) < 3:
        # YouTube wants several chapters — force thirds
        stamps = sorted({0, max(1, minutes // 3), max(2, (2 * minutes) // 3)})

    def _stamp(total_min: int) -> str:
        if total_min <= 0:
            return "0:00"
        h = total_min // 60
        m = total_min % 60
        if h:
            return f"{h}:{m:02d}:00"
        return f"{m}:00"

    lines = ["Kapitel / Chapters:"]
    for i, m in enumerate(stamps):
        if m == 0:
            label = f"Start — {short}"
        elif i == len(stamps) - 1:
            label = "Weiter / weiter entspannen"
        else:
            label = f"Teil {i + 1} — ruhig weiter"
        lines.append(f"{_stamp(m)} {label}")
    return "\n".join(lines)


def ensure_description_seo(
    description: str,
    *,
    topic: str = "",
    keywords: list[str] | None = None,
    duration_minutes: int | None = None,
) -> tuple[str, list[str]]:
    """
    Put primary keywords in the first ~200 chars and append chapters when missing.
    """
    fixes: list[str] = []
    body = (description or "").strip()
    kws = [k for k in (keywords or topic_keywords(topic)) if k]
    # Always include calm anchors
    for calm in ("schlafen", "ambient", "ohne Midroll"):
        if not any(_fold(calm) == _fold(k) for k in kws):
            kws.append(calm)

    lead_bits = []
    topic_s = _collapse(topic)
    if topic_s:
        lead_bits.append(topic_s)
    # Distinct keyword phrase for the hook
    hook_kws = []
    seen = set()
    for k in kws:
        fk = _fold(k)
        if fk in seen or (topic_s and fk in _fold(topic_s)):
            continue
        seen.add(fk)
        hook_kws.append(k)
        if len(hook_kws) >= 4:
            break
    if hook_kws:
        lead_bits.append(" · ".join(hook_kws))
    lead = " — ".join(lead_bits) if lead_bits else "Ambient Sleep Loop"
    if len(lead) > DESCRIPTION_KEYWORD_WINDOW - 20:
        lead = lead[: DESCRIPTION_KEYWORD_WINDOW - 23].rstrip(" ·—") + "…"

    head = body.split("\n", 1)[0] if body else ""
    window = (body or "")[:DESCRIPTION_KEYWORD_WINDOW]
    window_f = _fold(window)
    missing = [
        k
        for k in (topic_keywords(topic, limit=4) + ["schlafen", "ambient"])
        if k and _fold(k) not in window_f
    ]
    if missing or not body:
        # Prepend SEO lead; keep rest of description
        rest = body
        if head and _fold(head) == _fold(lead):
            rest = body
        elif body:
            rest = f"{lead}\n\n{body}"
        else:
            rest = (
                f"{lead}\n\n"
                "Ohne Midroll — durchgehende Atmosphäre zum Entspannen und Einschlafen."
            )
        body = rest
        fixes.append("description_keyword_lead")

    minutes = int(duration_minutes or 0)
    if minutes <= 0:
        try:
            from ..upload_defaults import FULL_MINUTES_DEFAULT

            minutes = int(FULL_MINUTES_DEFAULT)
        except Exception:  # noqa: BLE001
            minutes = 60
    if not _has_chapter_block(body):
        chapters = format_video_chapters(minutes, topic=topic_s or "Ambient")
        body = body.rstrip() + "\n\n" + chapters + "\n"
        fixes.append("description_chapters")

    # YouTube description soft limit safety (upload path also cleans)
    if len(body) > 4900:
        body = body[:4900].rstrip()
        fixes.append("description_trim_4900")
    return body, fixes


def ensure_min_tags(
    tags: list[str] | None,
    *,
    topic: str = "",
    extra: list[str] | None = None,
    min_tags: int = MIN_TAGS,
    max_tags: int = MAX_TAGS,
) -> tuple[list[str], list[str]]:
    """Ensure at least min_tags relevant tags (YouTube allows up to 500 chars / many tags; we keep ≤15)."""
    fixes: list[str] = []
    out: list[str] = []
    seen: set[str] = set()

    def add(tag: str) -> None:
        t = _collapse(tag)
        if not t or len(t) > 60:
            return
        key = _fold(t)
        if key in seen:
            return
        seen.add(key)
        out.append(t)

    for t in tags or []:
        add(str(t))
    for t in extra or []:
        add(str(t))
    for t in topic_keywords(topic, limit=8):
        add(t)
    # Niche catalog suggestions only when the topic actually matches a niche.
    try:
        from ..niches import check_niche

        niche = check_niche(topic or "")
        if niche.get("matched_niche_id"):
            for t in niche.get("keywords_suggested") or []:
                add(str(t))
    except Exception:  # noqa: BLE001
        pass
    topic_l = (topic or "").lower()
    rainish = any(tok in topic_l for tok in ("rain", "regen", "fireplace", "kamin"))
    for t in _DEFAULT_TAG_POOL:
        low = t.lower()
        if not rainish and any(
            tok in low for tok in ("rain", "fireplace", "regen", "kamin")
        ):
            continue
        add(t)
        if len(out) >= min_tags:
            break

    if len(out) < min_tags:
        # Last resort fillers still on-topic
        for i, t in enumerate(("sleep sounds", "relaxing", "meditation ambient", "night ambience", "soft rain")):
            add(t)
            if len(out) >= min_tags:
                break
        fixes.append(f"tags_padded_fallback:{len(out)}")
    elif len(tags or []) < min_tags:
        fixes.append(f"tags_padded:{len(out)}")

    return out[:max_tags], fixes


def thumbnail_seo_hint_lines() -> list[str]:
    """Hints injected into thumbnail generation prompts when present."""
    return [
        "Tight crop: Motiv groß und nah, wenig leerer Rand.",
        "Calmer colors: gedämpfte, ruhige Töne — kein grelles Neon, keine harten Kontrast-Schreie.",
        "Clear focus: genau ein Ankerobjekt scharf und zentral lesbar (auch klein auf Mobile).",
    ]


def apply_thumbnail_prompt_hints(prompt: str) -> tuple[str, list[str]]:
    """Append SEO thumbnail hints if the prompt exists and lacks them."""
    text = (prompt or "").strip()
    if not text:
        return text, []
    folded = _fold(text)
    needed = []
    mapping = [
        ("tight crop", "tight crop"),
        ("calmer colors", "calmer colors"),
        ("clear focus", "clear focus"),
        ("enger ausschnitt", "tight crop"),
        ("gedaempfte", "calmer colors"),
        ("gedämpfte", "calmer colors"),
        ("klares fokus", "clear focus"),
        ("ankerobjekt", "clear focus"),
    ]
    present = {key for needle, key in mapping if needle in folded}
    hints = thumbnail_seo_hint_lines()
    # Map hint lines to keys
    for line, key in zip(
        hints,
        ("tight crop", "calmer colors", "clear focus"),
        strict=True,
    ):
        if key not in present:
            needed.append(line)
    if not needed:
        return text, []
    return text.rstrip() + " " + " ".join(needed), ["thumbnail_prompt_hints"]


def autofix_youtube_metadata(
    *,
    title: str = "",
    description: str = "",
    tags: list[str] | None = None,
    topic: str = "",
    duration_minutes: int | None = None,
    keywords: list[str] | None = None,
    soft_title_max: int = TITLE_SOFT_MAX,
) -> dict[str, Any]:
    """
    One-shot autofix for prepare + publish.
    Returns title, description, tags, fixes[], and scoring flags.
    """
    topic_s = _collapse(topic) or _collapse(title)
    kw = list(keywords or []) or topic_keywords(topic_s)
    new_title, title_fixes = shorten_youtube_title(
        title or topic_s or "Ambient Loop",
        topic=topic_s,
        soft_max=soft_title_max,
    )
    new_desc, desc_fixes = ensure_description_seo(
        description,
        topic=topic_s,
        keywords=kw,
        duration_minutes=duration_minutes,
    )
    new_tags, tag_fixes = ensure_min_tags(tags, topic=topic_s, extra=kw)
    fixes = title_fixes + desc_fixes + tag_fixes
    return {
        "title": new_title,
        "description": new_desc,
        "tags": new_tags,
        "fixes": fixes,
        "score": {
            "title_len": len(new_title),
            "title_ok": len(new_title) <= TITLE_HARD_MAX,
            "title_soft_ok": len(new_title) <= soft_title_max,
            "description_keyword_window_ok": any(
                _fold(k) in _fold(new_desc[:DESCRIPTION_KEYWORD_WINDOW])
                for k in (kw[:3] or topic_keywords(topic_s, limit=3))
            )
            if (kw or topic_s)
            else True,
            "has_chapters": _has_chapter_block(new_desc),
            "tag_count": len(new_tags),
            "tags_ok": len(new_tags) >= MIN_TAGS,
        },
    }
