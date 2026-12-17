"""Postgres persistence for Loop metadata (paths, not blobs).

Connection via DATABASE_URL in repo-root `.env` (QualiFi/Manager pattern).
When unset or unreachable, all helpers no-op so the filesystem remains usable.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT / "migrations"
_LOCK = threading.RLock()
_SCHEMA_READY = False
_LAST_ERROR: str | None = None


def database_url() -> str | None:
    """Return DATABASE_URL from env (after load_project_env), or None."""
    try:
        from .access import load_project_env

        load_project_env()
    except Exception:  # noqa: BLE001
        pass
    raw = (os.environ.get("DATABASE_URL") or "").strip()
    if not raw or raw.lower() in {"", "none", "off", "disabled"}:
        return None
    # Strip Prisma-style ?schema=public if present (psycopg ignores unknown opts
    # poorly on some drivers — keep host/db/user/pass only when needed).
    return raw


def configured() -> bool:
    return bool(database_url())


def last_error() -> str | None:
    return _LAST_ERROR


def _set_error(exc: BaseException | str | None) -> None:
    global _LAST_ERROR
    if exc is None:
        _LAST_ERROR = None
    else:
        _LAST_ERROR = str(exc)[:500]


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else None, ensure_ascii=False, default=str)


@contextmanager
def connect(*, autocommit: bool = False) -> Iterator[Any]:
    """Yield a psycopg connection or raise if DB is not configured/available."""
    url = database_url()
    if not url:
        raise RuntimeError("DATABASE_URL not set")
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            "psycopg not installed — pip install 'psycopg[binary]>=3.1'"
        ) from exc
    conn = psycopg.connect(url, autocommit=autocommit)
    try:
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()


def ping() -> dict[str, Any]:
    """Connectivity probe for /api/health and access status."""
    url = database_url()
    if not url:
        return {
            "configured": False,
            "ok": False,
            "error": "DATABASE_URL fehlt in .env",
        }
    try:
        with connect(autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        _set_error(None)
        return {"configured": True, "ok": True, "error": None}
    except Exception as exc:  # noqa: BLE001
        _set_error(exc)
        return {"configured": True, "ok": False, "error": str(exc)[:300]}


def ensure_schema() -> bool:
    """Apply migrations/*.sql in order when DB is up (idempotent)."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return True
    if not database_url():
        return False
    paths = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not paths:
        logger.warning("no migration files in %s", MIGRATIONS_DIR)
        return False
    with _LOCK:
        if _SCHEMA_READY:
            return True
        try:
            with connect(autocommit=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS schema_migrations (
                          version TEXT PRIMARY KEY,
                          applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        )
                        """
                    )
                    for path in paths:
                        version = path.stem
                        cur.execute(
                            "SELECT 1 FROM schema_migrations WHERE version = %s",
                            (version,),
                        )
                        if cur.fetchone():
                            continue
                        sql = path.read_text(encoding="utf-8")
                        cur.execute(sql)
                        cur.execute(
                            """
                            INSERT INTO schema_migrations (version)
                            VALUES (%s)
                            ON CONFLICT (version) DO NOTHING
                            """,
                            (version,),
                        )
            _SCHEMA_READY = True
            _set_error(None)
            return True
        except Exception as exc:  # noqa: BLE001
            _set_error(exc)
            logger.warning("ensure_schema failed: %s", exc)
            return False


def get_youtube_research_cache(topic_key: str) -> dict[str, Any] | None:
    """Return a non-expired youtube_research_cache row as a dict, or None."""

    def _inner() -> dict[str, Any] | None:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT topic_key, topic, query, source, items_json, notes_json,
                           result_json, fetched_at, expires_at
                    FROM youtube_research_cache
                    WHERE topic_key = %s AND expires_at > NOW()
                    """,
                    (topic_key,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                cols = [
                    "topic_key",
                    "topic",
                    "query",
                    "source",
                    "items_json",
                    "notes_json",
                    "result_json",
                    "fetched_at",
                    "expires_at",
                ]
                data = dict(zip(cols, row))
                for key in ("items_json", "notes_json", "result_json"):
                    val = data.get(key)
                    if isinstance(val, str):
                        try:
                            data[key] = json.loads(val)
                        except json.JSONDecodeError:
                            pass
                return data

    return _safe(_inner)


def upsert_youtube_research_cache(
    *,
    topic_key: str,
    topic: str,
    query: str,
    source: str,
    items: list[Any],
    notes: list[Any],
    result: dict[str, Any],
    fetched_at: datetime,
    expires_at: datetime,
) -> None:
    """Insert or refresh a youtube research cache row."""

    def _inner() -> None:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO youtube_research_cache (
                      topic_key, topic, query, source,
                      items_json, notes_json, result_json,
                      fetched_at, expires_at, updated_at
                    ) VALUES (
                      %s, %s, %s, %s,
                      %s::jsonb, %s::jsonb, %s::jsonb,
                      %s, %s, NOW()
                    )
                    ON CONFLICT (topic_key) DO UPDATE SET
                      topic = EXCLUDED.topic,
                      query = EXCLUDED.query,
                      source = EXCLUDED.source,
                      items_json = EXCLUDED.items_json,
                      notes_json = EXCLUDED.notes_json,
                      result_json = EXCLUDED.result_json,
                      fetched_at = EXCLUDED.fetched_at,
                      expires_at = EXCLUDED.expires_at,
                      updated_at = NOW()
                    """,
                    (
                        topic_key,
                        topic,
                        query,
                        source,
                        _json(items),
                        _json(notes),
                        _json(result),
                        fetched_at,
                        expires_at,
                    ),
                )

    _safe(_inner)


def delete_youtube_research_cache(topic_key: str) -> bool:
    """Delete one youtube_research_cache row by topic_key. Returns True if a row went away."""

    def _inner() -> bool:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM youtube_research_cache WHERE topic_key = %s",
                    (topic_key,),
                )
                return (cur.rowcount or 0) > 0

    return bool(_safe(_inner) or False)


def get_google_trends_proxy(
    *,
    keywords: list[str],
    gprop: str,
    geo: str,
    timeframe: str,
) -> list[dict[str, Any]] | None:
    """Non-expired trend points for the full keyword set, or None if incomplete."""

    def _inner() -> list[dict[str, Any]] | None:
        if not keywords:
            return None
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT keyword, point_date, interest, gprop, geo, timeframe,
                           fetched_at, expires_at
                    FROM google_trends_proxy
                    WHERE keyword = ANY(%s)
                      AND gprop = %s
                      AND geo = %s
                      AND timeframe = %s
                      AND expires_at > NOW()
                    ORDER BY keyword, point_date
                    """,
                    (keywords, gprop, geo, timeframe),
                )
                rows = cur.fetchall()
        if not rows:
            return None
        found = {row[0] for row in rows}
        if found != set(keywords):
            return None
        out: list[dict[str, Any]] = []
        for keyword, point_date, interest, gp, geo_v, tf, fetched_at, expires_at in rows:
            date_s = point_date.isoformat() if hasattr(point_date, "isoformat") else str(point_date)
            out.append(
                {
                    "keyword": keyword,
                    "date": date_s[:10],
                    "interest": int(interest),
                    "gprop": gp,
                    "geo": geo_v,
                    "timeframe": tf,
                    "fetched_at": fetched_at,
                    "expires_at": expires_at,
                }
            )
        return out

    return _safe(_inner)


def replace_google_trends_proxy(
    *,
    points: list[dict[str, Any]],
    keywords: list[str],
    gprop: str,
    geo: str,
    timeframe: str,
    fetched_at: datetime,
    expires_at: datetime,
) -> None:
    """Replace cached 0–100 points for this comparison set."""

    def _inner() -> None:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM google_trends_proxy
                    WHERE keyword = ANY(%s)
                      AND gprop = %s
                      AND geo = %s
                      AND timeframe = %s
                    """,
                    (keywords, gprop, geo, timeframe),
                )
                for row in points:
                    cur.execute(
                        """
                        INSERT INTO google_trends_proxy (
                          keyword, point_date, interest, gprop, geo, timeframe,
                          fetched_at, expires_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            row["keyword"],
                            row["date"],
                            int(row["interest"]),
                            gprop,
                            geo,
                            timeframe,
                            fetched_at,
                            expires_at,
                        ),
                    )

    _safe(_inner)


def upsert_youtube_volume_rank(
    *,
    keyword: str,
    score_raw: float,
    score_0_100: int,
    views_sum: int,
    result_count: int,
    avg_age_days: float,
    source_topic: str,
    source_query: str,
    cache_fetched_at: datetime | None,
    expires_at: datetime,
    competition_0_100: int | None = None,
    competition_label: str | None = None,
    competition_gini: float | None = None,
    competition_channel_count: int | None = None,
    competition_video_count: int | None = None,
    competition_large_share: float | None = None,
) -> None:
    """Insert or refresh one cache-derived volume + competition rank row."""

    def _inner() -> None:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO youtube_volume_rank (
                      keyword, score_raw, score_0_100, views_sum, result_count,
                      avg_age_days, source_topic, source_query, cache_fetched_at,
                      computed_at, expires_at,
                      competition_0_100, competition_label, competition_gini,
                      competition_channel_count, competition_video_count,
                      competition_large_share
                    ) VALUES (
                      %s, %s, %s, %s, %s,
                      %s, %s, %s, %s,
                      NOW(), %s,
                      %s, %s, %s,
                      %s, %s,
                      %s
                    )
                    ON CONFLICT (keyword) DO UPDATE SET
                      score_raw = EXCLUDED.score_raw,
                      score_0_100 = EXCLUDED.score_0_100,
                      views_sum = EXCLUDED.views_sum,
                      result_count = EXCLUDED.result_count,
                      avg_age_days = EXCLUDED.avg_age_days,
                      source_topic = EXCLUDED.source_topic,
                      source_query = EXCLUDED.source_query,
                      cache_fetched_at = EXCLUDED.cache_fetched_at,
                      computed_at = NOW(),
                      expires_at = EXCLUDED.expires_at,
                      competition_0_100 = EXCLUDED.competition_0_100,
                      competition_label = EXCLUDED.competition_label,
                      competition_gini = EXCLUDED.competition_gini,
                      competition_channel_count = EXCLUDED.competition_channel_count,
                      competition_video_count = EXCLUDED.competition_video_count,
                      competition_large_share = EXCLUDED.competition_large_share
                    """,
                    (
                        keyword,
                        float(score_raw),
                        int(score_0_100),
                        int(views_sum),
                        int(result_count),
                        float(avg_age_days),
                        source_topic,
                        source_query,
                        cache_fetched_at,
                        expires_at,
                        competition_0_100,
                        competition_label,
                        competition_gini,
                        competition_channel_count,
                        competition_video_count,
                        competition_large_share,
                    ),
                )

    _safe(_inner)


def list_youtube_volume_ranks(keywords: list[str] | None = None) -> list[dict[str, Any]]:
    """Non-expired volume ranks, optionally filtered to keywords."""

    def _inner() -> list[dict[str, Any]]:
        with connect() as conn:
            with conn.cursor() as cur:
                if keywords:
                    cur.execute(
                        """
                        SELECT keyword, score_raw, score_0_100, views_sum, result_count,
                               avg_age_days, source_topic, source_query,
                               cache_fetched_at, computed_at, expires_at,
                               competition_0_100, competition_label, competition_gini,
                               competition_channel_count, competition_video_count,
                               competition_large_share
                        FROM youtube_volume_rank
                        WHERE expires_at > NOW() AND keyword = ANY(%s)
                        ORDER BY score_0_100 DESC, keyword
                        """,
                        (keywords,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT keyword, score_raw, score_0_100, views_sum, result_count,
                               avg_age_days, source_topic, source_query,
                               cache_fetched_at, computed_at, expires_at,
                               competition_0_100, competition_label, competition_gini,
                               competition_channel_count, competition_video_count,
                               competition_large_share
                        FROM youtube_volume_rank
                        WHERE expires_at > NOW()
                        ORDER BY score_0_100 DESC, keyword
                        """
                    )
                rows = cur.fetchall()
        cols = [
            "keyword",
            "score_raw",
            "score_0_100",
            "views_sum",
            "result_count",
            "avg_age_days",
            "source_topic",
            "source_query",
            "cache_fetched_at",
            "computed_at",
            "expires_at",
            "competition_0_100",
            "competition_label",
            "competition_gini",
            "competition_channel_count",
            "competition_video_count",
            "competition_large_share",
        ]
        return [dict(zip(cols, row)) for row in rows]

    return _safe(_inner) or []


def _safe(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Run a DB write; never raise into callers (filesystem remains primary)."""
    if not database_url():
        return None
    try:
        ensure_schema()
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        _set_error(exc)
        logger.warning("db.%s failed: %s", getattr(fn, "__name__", fn), exc)
        return None


def _rel_to_run(run_dir: Path | str, path: Path | str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    try:
        return str(p.resolve().relative_to(Path(run_dir).resolve()))
    except (OSError, ValueError):
        return str(path)


def upsert_run(manifest: Any) -> bool:
    """Persist run row from a RunManifest (or duck-typed object)."""

    def _do() -> bool:
        run_id = str(getattr(manifest, "run_id", "") or "")
        if not run_id:
            return False
        run_dir = str(getattr(manifest, "run_dir", "") or "")
        stage = getattr(manifest, "stage", "scaffold")
        stage_s = stage.value if hasattr(stage, "value") else str(stage or "scaffold")
        decisions = getattr(manifest, "decisions", None) or {}
        niche = decisions.get("niche") if isinstance(decisions, dict) else {}
        notes = getattr(manifest, "notes", None) or []
        research = getattr(manifest, "research", None) or {}
        qc = getattr(manifest, "qc", None) or {}
        tags: list[Any] = []
        if isinstance(decisions, dict):
            upload = decisions.get("upload") or {}
            if isinstance(upload, dict) and upload.get("tags"):
                tags = list(upload.get("tags") or [])
        full_path = getattr(manifest, "full_path", None)
        preview_path = getattr(manifest, "preview_path", None)
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO runs (
                      run_id, topic, theme_id, stage, duration_minutes,
                      title, description, run_dir, full_path, preview_path,
                      niche_json, decisions_json, notes_json, research_json,
                      qc_json, tags_json, updated_at
                    ) VALUES (
                      %(run_id)s, %(topic)s, %(theme_id)s, %(stage)s, %(duration_minutes)s,
                      %(title)s, %(description)s, %(run_dir)s, %(full_path)s, %(preview_path)s,
                      %(niche_json)s::jsonb, %(decisions_json)s::jsonb, %(notes_json)s::jsonb,
                      %(research_json)s::jsonb, %(qc_json)s::jsonb, %(tags_json)s::jsonb,
                      NOW()
                    )
                    ON CONFLICT (run_id) DO UPDATE SET
                      topic = EXCLUDED.topic,
                      theme_id = EXCLUDED.theme_id,
                      stage = EXCLUDED.stage,
                      duration_minutes = EXCLUDED.duration_minutes,
                      title = EXCLUDED.title,
                      description = EXCLUDED.description,
                      run_dir = EXCLUDED.run_dir,
                      full_path = EXCLUDED.full_path,
                      preview_path = EXCLUDED.preview_path,
                      niche_json = EXCLUDED.niche_json,
                      decisions_json = EXCLUDED.decisions_json,
                      notes_json = EXCLUDED.notes_json,
                      research_json = EXCLUDED.research_json,
                      qc_json = EXCLUDED.qc_json,
                      tags_json = EXCLUDED.tags_json,
                      updated_at = NOW()
                    """,
                    {
                        "run_id": run_id,
                        "topic": str(getattr(manifest, "topic", "") or ""),
                        "theme_id": str(getattr(manifest, "theme_id", "") or ""),
                        "stage": stage_s,
                        "duration_minutes": int(
                            getattr(manifest, "duration_minutes", 0) or 0
                        ),
                        "title": str(getattr(manifest, "title", "") or ""),
                        "description": str(getattr(manifest, "description", "") or ""),
                        "run_dir": run_dir,
                        "full_path": _rel_to_run(run_dir, full_path) or full_path,
                        "preview_path": _rel_to_run(run_dir, preview_path)
                        or preview_path,
                        "niche_json": _json(niche or {}),
                        "decisions_json": _json(decisions),
                        "notes_json": _json(notes),
                        "research_json": _json(research),
                        "qc_json": _json(qc),
                        "tags_json": _json(tags),
                    },
                )
        # After commit: asset path index (no blobs) — separate connections need FK visible
        assets = getattr(manifest, "assets", None) or {}
        if isinstance(assets, dict):
            for kind, path in assets.items():
                upsert_asset(
                    run_id,
                    kind=str(kind),
                    path=str(path),
                    run_dir=run_dir,
                    provenance={},
                )
        for prov in getattr(manifest, "provenance", None) or []:
            if isinstance(prov, dict):
                p = prov
            elif hasattr(prov, "model_dump"):
                p = prov.model_dump()
            else:
                continue
            path = p.get("path")
            if not path:
                continue
            upsert_asset(
                run_id,
                kind=str(p.get("kind") or "file"),
                path=str(path),
                run_dir=run_dir,
                sha256=p.get("sha256"),
                provenance=p,
            )
        return True

    return bool(_safe(_do))


def upsert_job(job: dict[str, Any]) -> bool:
    def _do() -> bool:
        job_id = str(job.get("id") or job.get("job_id") or "")
        if not job_id:
            return False
        run_id = job.get("run_id")
        # Ensure parent run exists (FK) — soft insert stub if missing
        if run_id:
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO runs (run_id, updated_at)
                        VALUES (%s, NOW())
                        ON CONFLICT (run_id) DO NOTHING
                        """,
                        (str(run_id),),
                    )
                    result = job.get("result")
                    # Keep result compact: drop nested full run if huge
                    result_store: Any = result
                    if isinstance(result, dict) and "run" in result:
                        run_payload = result.get("run")
                        if isinstance(run_payload, dict):
                            result_store = {
                                "run_id": run_payload.get("run_id") or run_id,
                                "stage": run_payload.get("stage"),
                                "summary": "run_payload_omitted",
                            }
                    cur.execute(
                        """
                        INSERT INTO jobs (
                          job_id, run_id, kind, status, error, result_json,
                          created_at, started_at, finished_at, updated_at
                        ) VALUES (
                          %(job_id)s, %(run_id)s, %(kind)s, %(status)s, %(error)s,
                          %(result_json)s::jsonb,
                          COALESCE(%(created_at)s::timestamptz, NOW()),
                          %(started_at)s::timestamptz,
                          %(finished_at)s::timestamptz,
                          NOW()
                        )
                        ON CONFLICT (job_id) DO UPDATE SET
                          run_id = EXCLUDED.run_id,
                          kind = EXCLUDED.kind,
                          status = EXCLUDED.status,
                          error = EXCLUDED.error,
                          result_json = EXCLUDED.result_json,
                          started_at = COALESCE(EXCLUDED.started_at, jobs.started_at),
                          finished_at = COALESCE(EXCLUDED.finished_at, jobs.finished_at),
                          updated_at = NOW()
                        """,
                        {
                            "job_id": job_id,
                            "run_id": str(run_id) if run_id else None,
                            "kind": str(job.get("kind") or "unknown"),
                            "status": str(job.get("status") or "queued"),
                            "error": job.get("error"),
                            "result_json": _json(result_store if result_store is not None else {}),
                            "created_at": job.get("created_at"),
                            "started_at": job.get("started_at"),
                            "finished_at": job.get("finished_at"),
                        },
                    )
        else:
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO jobs (
                          job_id, run_id, kind, status, error, result_json,
                          created_at, started_at, finished_at, updated_at
                        ) VALUES (
                          %(job_id)s, NULL, %(kind)s, %(status)s, %(error)s,
                          %(result_json)s::jsonb,
                          COALESCE(%(created_at)s::timestamptz, NOW()),
                          %(started_at)s::timestamptz,
                          %(finished_at)s::timestamptz,
                          NOW()
                        )
                        ON CONFLICT (job_id) DO UPDATE SET
                          kind = EXCLUDED.kind,
                          status = EXCLUDED.status,
                          error = EXCLUDED.error,
                          result_json = EXCLUDED.result_json,
                          started_at = COALESCE(EXCLUDED.started_at, jobs.started_at),
                          finished_at = COALESCE(EXCLUDED.finished_at, jobs.finished_at),
                          updated_at = NOW()
                        """,
                        {
                            "job_id": job_id,
                            "kind": str(job.get("kind") or "unknown"),
                            "status": str(job.get("status") or "queued"),
                            "error": job.get("error"),
                            "result_json": _json(job.get("result") or {}),
                            "created_at": job.get("created_at"),
                            "started_at": job.get("started_at"),
                            "finished_at": job.get("finished_at"),
                        },
                    )
        return True

    return bool(_safe(_do))


def get_job(job_id: str) -> dict[str, Any] | None:
    def _do() -> dict[str, Any] | None:
        with connect(autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT job_id, run_id, kind, status, error, result_json,
                           created_at, started_at, finished_at
                    FROM jobs WHERE job_id = %s
                    """,
                    (job_id,),
                )
                row = cur.fetchone()
        if not row:
            return None

        def _iso(v: Any) -> str | None:
            if v is None:
                return None
            if isinstance(v, datetime):
                if v.tzinfo is None:
                    v = v.replace(tzinfo=timezone.utc)
                return v.isoformat()
            return str(v)

        return {
            "id": row[0],
            "run_id": row[1],
            "kind": row[2],
            "status": row[3],
            "error": row[4],
            "result": row[5] if isinstance(row[5], dict) else (row[5] or {}),
            "created_at": _iso(row[6]),
            "started_at": _iso(row[7]),
            "finished_at": _iso(row[8]),
        }

    return _safe(_do)


def upsert_prompts(
    run_id: str,
    prompts: dict[str, str],
    *,
    hard_rules: dict[str, Any] | None = None,
    files: dict[str, str] | None = None,
) -> bool:
    def _do() -> bool:
        # Ensure run row exists for FK
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO runs (run_id, updated_at)
                    VALUES (%s, NOW()) ON CONFLICT (run_id) DO NOTHING
                    """,
                    (run_id,),
                )
                for kind, body in (prompts or {}).items():
                    kind_s = str(kind)
                    if kind_s not in ("scene", "seedance", "thumbnail", "other"):
                        kind_s = "other"
                    path = (files or {}).get(kind) or (files or {}).get(kind_s)
                    rules = (hard_rules or {}).get(kind) if hard_rules else None
                    cur.execute(
                        """
                        INSERT INTO prompts (
                          run_id, kind, body, hard_rules_json, path, updated_at
                        ) VALUES (
                          %s, %s, %s, %s::jsonb, %s, NOW()
                        )
                        ON CONFLICT (run_id, kind) DO UPDATE SET
                          body = EXCLUDED.body,
                          hard_rules_json = EXCLUDED.hard_rules_json,
                          path = COALESCE(EXCLUDED.path, prompts.path),
                          updated_at = NOW()
                        """,
                        (
                            run_id,
                            kind_s,
                            str(body or ""),
                            _json(rules if rules is not None else []),
                            path,
                        ),
                    )
        return True

    return bool(_safe(_do))


def insert_qc(
    run_id: str,
    *,
    kind: str,
    payload: dict[str, Any],
    path: str | None = None,
    ok_for_1080p: bool | None = None,
) -> bool:
    def _do() -> bool:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO runs (run_id, updated_at)
                    VALUES (%s, NOW()) ON CONFLICT (run_id) DO NOTHING
                    """,
                    (run_id,),
                )
                ok = ok_for_1080p
                if ok is None and isinstance(payload, dict):
                    if "ok_for_1080p" in payload:
                        ok = bool(payload.get("ok_for_1080p"))
                    elif "passed" in payload:
                        ok = bool(payload.get("passed"))
                cur.execute(
                    """
                    INSERT INTO qc_results (
                      run_id, kind, ok_for_1080p, payload_json, path
                    ) VALUES (%s, %s, %s, %s::jsonb, %s)
                    """,
                    (run_id, kind, ok, _json(payload or {}), path),
                )
                # Mirror latest QC onto runs.qc_json for quick reads
                cur.execute(
                    """
                    UPDATE runs SET
                      qc_json = %s::jsonb,
                      updated_at = NOW()
                    WHERE run_id = %s
                    """,
                    (_json(payload or {}), run_id),
                )
        return True

    return bool(_safe(_do))


def upsert_upload_package(
    run_id: str,
    *,
    title: str = "",
    description: str = "",
    tags: list[str] | None = None,
    midroll_seconds: int | None = None,
    privacy_status: str = "private",
    video_rel: str | None = None,
    thumbnail_rel: str | None = None,
    warnings: list[str] | None = None,
    youtube_video_id: str | None = None,
    youtube_url: str | None = None,
    privacy_applied: str | None = None,
    uploaded_at: str | None = None,
    publish_status: str | None = None,
    publish_target: str | None = None,
    publish_package_id: str | None = None,
    publish_error: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> bool:
    def _do() -> bool:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO runs (run_id, updated_at)
                    VALUES (%s, NOW()) ON CONFLICT (run_id) DO NOTHING
                    """,
                    (run_id,),
                )
                cur.execute(
                    """
                    INSERT INTO upload_packages (
                      run_id, title, description, tags_json, midroll_seconds,
                      privacy_status, video_rel, thumbnail_rel, warnings_json,
                      youtube_video_id, youtube_url, privacy_applied,
                      uploaded_at, updated_at,
                      publish_status, publish_target, publish_package_id,
                      publish_error_json, idempotency_key
                    ) VALUES (
                      %(run_id)s, %(title)s, %(description)s, %(tags_json)s::jsonb,
                      %(midroll_seconds)s, %(privacy_status)s, %(video_rel)s,
                      %(thumbnail_rel)s, %(warnings_json)s::jsonb,
                      %(youtube_video_id)s, %(youtube_url)s, %(privacy_applied)s,
                      %(uploaded_at)s::timestamptz, NOW(),
                      COALESCE(%(publish_status)s, 'draft'), %(publish_target)s,
                      %(publish_package_id)s, %(publish_error_json)s::jsonb,
                      %(idempotency_key)s
                    )
                    ON CONFLICT (run_id) DO UPDATE SET
                      title = EXCLUDED.title,
                      description = EXCLUDED.description,
                      tags_json = EXCLUDED.tags_json,
                      midroll_seconds = COALESCE(
                        EXCLUDED.midroll_seconds, upload_packages.midroll_seconds
                      ),
                      privacy_status = EXCLUDED.privacy_status,
                      video_rel = COALESCE(EXCLUDED.video_rel, upload_packages.video_rel),
                      thumbnail_rel = COALESCE(
                        EXCLUDED.thumbnail_rel, upload_packages.thumbnail_rel
                      ),
                      warnings_json = EXCLUDED.warnings_json,
                      youtube_video_id = COALESCE(
                        EXCLUDED.youtube_video_id, upload_packages.youtube_video_id
                      ),
                      youtube_url = COALESCE(
                        EXCLUDED.youtube_url, upload_packages.youtube_url
                      ),
                      privacy_applied = COALESCE(
                        EXCLUDED.privacy_applied, upload_packages.privacy_applied
                      ),
                      uploaded_at = COALESCE(
                        EXCLUDED.uploaded_at, upload_packages.uploaded_at
                      ),
                      publish_status = COALESCE(
                        EXCLUDED.publish_status, upload_packages.publish_status
                      ),
                      publish_target = COALESCE(
                        EXCLUDED.publish_target, upload_packages.publish_target
                      ),
                      publish_package_id = COALESCE(
                        EXCLUDED.publish_package_id,
                        upload_packages.publish_package_id
                      ),
                      publish_error_json = COALESCE(
                        EXCLUDED.publish_error_json,
                        upload_packages.publish_error_json
                      ),
                      idempotency_key = COALESCE(
                        EXCLUDED.idempotency_key, upload_packages.idempotency_key
                      ),
                      updated_at = NOW()
                    """,
                    {
                        "run_id": run_id,
                        "title": title or "",
                        "description": description or "",
                        "tags_json": _json(tags or []),
                        "midroll_seconds": midroll_seconds,
                        "privacy_status": privacy_status or "private",
                        "video_rel": video_rel,
                        "thumbnail_rel": thumbnail_rel,
                        "warnings_json": _json(warnings or []),
                        "youtube_video_id": youtube_video_id,
                        "youtube_url": youtube_url,
                        "privacy_applied": privacy_applied,
                        "uploaded_at": uploaded_at,
                        "publish_status": publish_status,
                        "publish_target": publish_target,
                        "publish_package_id": publish_package_id,
                        "publish_error_json": _json(publish_error)
                        if publish_error is not None
                        else None,
                        "idempotency_key": idempotency_key,
                    },
                )
        return True

    return bool(_safe(_do))


def upsert_publish_target(
    run_id: str,
    target: str,
    *,
    approved: bool | None = None,
    publish_status: str | None = None,
    package_id: str | None = None,
    external_id: str | None = None,
    external_url: str | None = None,
    error: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    clear_error: bool = False,
) -> bool:
    """Upsert per-platform publish row (approve / status / external id)."""

    def _do() -> bool:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO runs (run_id, updated_at)
                    VALUES (%s, NOW()) ON CONFLICT (run_id) DO NOTHING
                    """,
                    (run_id,),
                )
                cur.execute(
                    """
                    INSERT INTO publish_targets (
                      run_id, target, approved, publish_status, package_id,
                      external_id, external_url, error_json, idempotency_key,
                      approved_at, published_at, updated_at
                    ) VALUES (
                      %(run_id)s, %(target)s,
                      COALESCE(%(approved)s, FALSE),
                      COALESCE(%(publish_status)s, 'draft'),
                      %(package_id)s, %(external_id)s, %(external_url)s,
                      %(error_json)s::jsonb, %(idempotency_key)s,
                      CASE WHEN %(approved)s IS TRUE THEN NOW() ELSE NULL END,
                      CASE WHEN %(publish_status)s = 'published' THEN NOW() ELSE NULL END,
                      NOW()
                    )
                    ON CONFLICT (run_id, target) DO UPDATE SET
                      approved = COALESCE(
                        EXCLUDED.approved, publish_targets.approved
                      ),
                      publish_status = COALESCE(
                        EXCLUDED.publish_status, publish_targets.publish_status
                      ),
                      package_id = COALESCE(
                        EXCLUDED.package_id, publish_targets.package_id
                      ),
                      external_id = COALESCE(
                        EXCLUDED.external_id, publish_targets.external_id
                      ),
                      external_url = COALESCE(
                        EXCLUDED.external_url, publish_targets.external_url
                      ),
                      error_json = CASE
                        WHEN %(clear_error)s THEN NULL
                        WHEN EXCLUDED.error_json IS NOT NULL THEN EXCLUDED.error_json
                        ELSE publish_targets.error_json
                      END,
                      idempotency_key = COALESCE(
                        EXCLUDED.idempotency_key, publish_targets.idempotency_key
                      ),
                      approved_at = CASE
                        WHEN %(approved)s IS TRUE THEN NOW()
                        WHEN %(approved)s IS FALSE THEN NULL
                        ELSE publish_targets.approved_at
                      END,
                      published_at = CASE
                        WHEN %(publish_status)s = 'published' THEN NOW()
                        ELSE publish_targets.published_at
                      END,
                      updated_at = NOW()
                    """,
                    {
                        "run_id": run_id,
                        "target": target,
                        "approved": approved,
                        "publish_status": publish_status,
                        "package_id": package_id,
                        "external_id": external_id,
                        "external_url": external_url,
                        "error_json": _json(error) if error is not None else None,
                        "idempotency_key": idempotency_key,
                        "clear_error": clear_error,
                    },
                )
        return True

    return bool(_safe(_do))


def list_publish_targets(run_id: str) -> list[dict[str, Any]]:
    def _inner() -> list[dict[str, Any]]:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT run_id, target, approved, publish_status, package_id,
                           external_id, external_url, error_json, idempotency_key,
                           approved_at, published_at, updated_at
                    FROM publish_targets
                    WHERE run_id = %s
                    ORDER BY target
                    """,
                    (run_id,),
                )
                rows = cur.fetchall()
        cols = [
            "run_id",
            "target",
            "approved",
            "publish_status",
            "package_id",
            "external_id",
            "external_url",
            "error_json",
            "idempotency_key",
            "approved_at",
            "published_at",
            "updated_at",
        ]
        out: list[dict[str, Any]] = []
        for row in rows:
            data = dict(zip(cols, row))
            err = data.get("error_json")
            if isinstance(err, str):
                try:
                    data["error_json"] = json.loads(err)
                except json.JSONDecodeError:
                    pass
            out.append(data)
        return out

    return _safe(_inner) or []


def upsert_asset(
    run_id: str,
    *,
    kind: str,
    path: str,
    run_dir: str | None = None,
    sha256: str | None = None,
    bytes_size: int | None = None,
    provenance: dict[str, Any] | None = None,
) -> bool:
    def _do() -> bool:
        rel = path
        abs_path = path
        if run_dir:
            rel = _rel_to_run(run_dir, path) or path
            try:
                abs_path = str(Path(path).resolve())
            except OSError:
                abs_path = path
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO runs (run_id, updated_at)
                    VALUES (%s, NOW()) ON CONFLICT (run_id) DO NOTHING
                    """,
                    (run_id,),
                )
                cur.execute(
                    """
                    INSERT INTO assets (
                      run_id, kind, rel_path, abs_path, sha256, bytes, provenance_json
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (run_id, kind, rel_path) DO UPDATE SET
                      abs_path = EXCLUDED.abs_path,
                      sha256 = COALESCE(EXCLUDED.sha256, assets.sha256),
                      bytes = COALESCE(EXCLUDED.bytes, assets.bytes),
                      provenance_json = EXCLUDED.provenance_json
                    """,
                    (
                        run_id,
                        kind,
                        rel,
                        abs_path,
                        sha256,
                        bytes_size,
                        _json(provenance or {}),
                    ),
                )
        return True

    return bool(_safe(_do))


def migrate_filesystem_runs(*, limit: int | None = None) -> dict[str, Any]:
    """Backfill DB from existing runs/*/meta (manifest, prompts, qc, upload paths)."""
    from .manifest import RUNS_DIR, load_manifest

    if not database_url():
        return {"ok": False, "error": "DATABASE_URL fehlt", "migrated": 0}
    if not ensure_schema():
        return {"ok": False, "error": last_error() or "schema failed", "migrated": 0}

    if not RUNS_DIR.exists():
        return {"ok": True, "migrated": 0, "skipped": 0, "errors": []}

    runs = sorted(
        [
            p
            for p in RUNS_DIR.iterdir()
            if p.is_dir() and (p / "meta" / "manifest.json").exists()
        ],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if limit is not None:
        runs = runs[: max(0, limit)]

    migrated = 0
    skipped = 0
    errors: list[str] = []
    for run_dir in runs:
        try:
            manifest = load_manifest(run_dir)
            upsert_run(manifest)
            # Prompts
            meta = run_dir / "meta"
            prompts: dict[str, str] = {}
            files: dict[str, str] = {}
            for kind, name in (
                ("scene", "scene_prompt.txt"),
                ("seedance", "seedance_prompt.txt"),
                ("thumbnail", "thumbnail_prompt.txt"),
            ):
                path = meta / name
                if path.is_file():
                    prompts[kind] = path.read_text(encoding="utf-8").strip()
                    files[kind] = f"meta/{name}"
            hard_rules = None
            prompts_json = meta / "prompts.json"
            if prompts_json.is_file():
                try:
                    sidecar = json.loads(prompts_json.read_text(encoding="utf-8"))
                    hard_rules = sidecar.get("hard_rules")
                except json.JSONDecodeError:
                    hard_rules = None
            if prompts:
                upsert_prompts(
                    manifest.run_id, prompts, hard_rules=hard_rules, files=files
                )
            # QC files
            for kind, fname in (
                ("draft", "qc_draft.json"),
                ("final_loop", "qc_final_loop.json"),
            ):
                qc_path = meta / fname
                if qc_path.is_file():
                    try:
                        payload = json.loads(qc_path.read_text(encoding="utf-8"))
                    except json.JSONDecodeError:
                        continue
                    insert_qc(
                        manifest.run_id,
                        kind=kind,
                        payload=payload if isinstance(payload, dict) else {},
                        path=f"meta/{fname}",
                    )
            # Upload package paths (out/)
            out = run_dir / "out"
            title = ""
            description = ""
            tags: list[str] = []
            if (out / "title.txt").is_file():
                title = (out / "title.txt").read_text(encoding="utf-8").strip()
            if (out / "description.txt").is_file():
                description = (out / "description.txt").read_text(encoding="utf-8")
            if (out / "tags.txt").is_file():
                tags = [
                    ln.strip()
                    for ln in (out / "tags.txt").read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                ]
            video_rel = None
            for name in (
                "full_180min_1080p.mp4",
                "full_90min_1080p.mp4",
                "final_loop_1080p.mp4",
                "draft_30s.mp4",
            ):
                if (out / name).is_file():
                    video_rel = f"out/{name}"
                    break
            if not video_rel and out.is_dir():
                for p in sorted(out.glob("full_*min_1080p.mp4")):
                    video_rel = f"out/{p.name}"
                    break
            if getattr(manifest, "full_path", None):
                video_rel = _rel_to_run(run_dir, manifest.full_path) or video_rel
            thumb_rel = "out/thumbnail.png" if (out / "thumbnail.png").is_file() else None
            wizard = (manifest.research or {}).get("wizard") or {}
            upsert_upload_package(
                manifest.run_id,
                title=title or (manifest.title or ""),
                description=description or (manifest.description or ""),
                tags=tags,
                midroll_seconds=0,
                privacy_status="private",
                video_rel=video_rel,
                thumbnail_rel=thumb_rel,
                youtube_video_id=wizard.get("youtube_video_id"),
                youtube_url=wizard.get("youtube_url"),
            )
            migrated += 1
        except Exception as exc:  # noqa: BLE001
            skipped += 1
            errors.append(f"{run_dir.name}: {exc}")
    return {
        "ok": True,
        "migrated": migrated,
        "skipped": skipped,
        "errors": errors[:20],
        "total_seen": len(runs),
    }


def status() -> dict[str, Any]:
    probe = ping()
    return {
        "configured": probe["configured"],
        "ok": probe["ok"],
        "error": probe.get("error") or last_error(),
        "schema_ready": _SCHEMA_READY,
        "env_var": "DATABASE_URL",
        "migrations_dir": str(MIGRATIONS_DIR),
    }
