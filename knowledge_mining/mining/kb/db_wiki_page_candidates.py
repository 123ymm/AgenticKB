"""Stage and review generated Wiki page updates in their compile batch."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from .db_wiki import WikiError, _build_page_changes, _json
from .wiki_markdown import annotate_legacy_wiki_body
from .wiki_schema import wiki_page_types

MAX_PAGE_CANDIDATE_BYTES = 128 * 1024
MAX_BATCH_CANDIDATE_BYTES = 16 * 1024 * 1024
PAGE_FIELDS = ("title", "page_type", "body_md", "frontmatter", "provenance")


def _schema_fingerprint(schema: dict) -> str:
    serialized = json.dumps(schema.get("page_types", []), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(serialized.encode()).hexdigest()


def _token_matches(value: Any, serialized: str | None) -> bool:
    return value == (datetime.fromisoformat(serialized) if serialized else None)


async def _batch(conn: Any, artifact_id: str, batch_id: str, *, lock: bool = False) -> dict:
    query = """SELECT details FROM kb_artifact_batches WHERE artifact_id = %s AND batch_id = %s
               AND channel = 'wiki_compile'"""
    cur = await conn.execute(query + (" FOR UPDATE" if lock else ""), (artifact_id, batch_id))
    row = await cur.fetchone()
    if row is None:
        raise WikiError("compile_not_found")
    return row["details"] or {}


async def _page(conn: Any, artifact_id: str, page_key: str) -> dict | None:
    cur = await conn.execute(
        """SELECT title, page_type, body_md, frontmatter, provenance, updated_at, origin, ordinal
           FROM kb_wiki_pages WHERE artifact_id = %s AND revision = 0 AND page_key = %s""",
        (artifact_id, page_key),
    )
    return await cur.fetchone()


def _can_apply(candidate: dict, art: dict, schema_token: Any, schema_fingerprint: str,
               page: dict | None) -> bool:
    return bool(page and page["origin"] == "machine" and art["draft_open"]
                and int(art["current_revision"]) == candidate["base_revision"]
                and _token_matches(schema_token, candidate["schema_token"])
                and schema_fingerprint == candidate["schema_fingerprint"]
                and _token_matches(page["updated_at"], candidate["page_token"]))


async def stage(wdb: Any, artifact_id: str, batch_id: str, page_key: str,
                base_updated_at: Any, proposed: dict) -> str:
    async with wdb._pool.connection() as conn:
        async with conn.transaction():
            art = await wdb._lock_wiki_artifact(conn, artifact_id)
            cur = await conn.execute(
                """SELECT details->>'state' AS state, details->>'page_candidates_bytes' AS bytes
                   FROM kb_artifact_batches WHERE artifact_id = %s AND batch_id = %s
                   AND channel = 'wiki_compile' FOR UPDATE""", (artifact_id, batch_id),
            )
            batch = await cur.fetchone()
            if not batch or batch["state"] != "writing":
                raise WikiError("invalid_compile_state")
            current = await _page(conn, artifact_id, page_key)
            if not current or current["origin"] != "machine" or current["updated_at"] != base_updated_at:
                return "conflict"
            schema, schema_token = await wdb._effective_draft_schema(conn, art)
            definition = wiki_page_types(schema).get(proposed["page_type"])
            after = {key: proposed[key] for key in PAGE_FIELDS}
            if definition is not None:
                after["body_md"] = annotate_legacy_wiki_body(after["body_md"], definition)
            after["frontmatter"] = {**after["frontmatter"], "type": after["page_type"]}
            before = {key: current[key] for key in PAGE_FIELDS}
            if before == after:
                return "reused"
            pages = await wdb._draft_pages(conn, artifact_id, only_page=page_key)
            preview = [{**p, **after} if p["page_key"] == page_key else p for p in pages]
            diagnostics = await wdb._diagnose_pages(conn, artifact_id, preview, schema, only_page=page_key)
            candidate_id = uuid5(NAMESPACE_URL, f"wiki-compile:{batch_id}:{page_key}").hex
            candidate = {"candidate_id": candidate_id, "artifact_id": artifact_id, "batch_id": batch_id,
                         "page_key": page_key, "status": "pending", "base_revision": int(art["current_revision"]),
                         "schema_token": schema_token.isoformat() if schema_token else None,
                         "schema_fingerprint": _schema_fingerprint(schema), "page_token": base_updated_at.isoformat(),
                         "before": before, "after": after, "flags": proposed["flags"], "diagnostics": diagnostics}
            size = len(_json(candidate).encode())
            total = int(batch["bytes"] or 0) + size
            if size > MAX_PAGE_CANDIDATE_BYTES or total > MAX_BATCH_CANDIDATE_BYTES:
                return "candidate_too_large"
            cur = await conn.execute(
                """UPDATE kb_artifact_batches SET details = details || jsonb_build_object(
                   'page_candidates', COALESCE(details->'page_candidates', '{}'::jsonb) || %s::jsonb,
                   'page_candidates_bytes', %s::int)
                   WHERE batch_id = %s AND NOT (COALESCE(details->'page_candidates', '{}'::jsonb) ? %s)""",
                (_json({candidate_id: candidate}), total, batch_id, candidate_id),
            )
            return "candidate" if cur.rowcount else "reused"


async def list_or_get(wdb: Any, artifact_id: str, batch_id: str, candidate_id: str | None = None) -> dict:
    async with wdb._pool.connection() as conn:
        details = await _batch(conn, artifact_id, batch_id)
        candidates = details.get("page_candidates") or {}
        if candidate_id is not None and candidate_id not in candidates:
            raise WikiError("page_candidate_not_found")
        cur = await conn.execute("SELECT * FROM kb_artifacts WHERE artifact_id = %s", (artifact_id,))
        art = await cur.fetchone()
        if art is None:
            raise WikiError("artifact_not_found")
        schema, token = await wdb._effective_draft_schema(conn, art)
        fingerprint = _schema_fingerprint(schema)
        cur = await conn.execute(
            "SELECT page_key, updated_at, origin FROM kb_wiki_pages WHERE artifact_id = %s AND revision = 0",
            (artifact_id,),
        )
        pages = {page["page_key"]: page for page in await cur.fetchall()}

        def summary(candidate: dict) -> dict:
            status = candidate["status"]
            if status == "pending":
                if details.get("state") != "completed":
                    status = "unavailable"
                elif not _can_apply(candidate, art, token, fingerprint, pages.get(candidate["page_key"])):
                    status = "stale"
            return {"candidate_id": candidate["candidate_id"], "page_key": candidate["page_key"],
                    "title": candidate["after"]["title"], "page_type": candidate["after"]["page_type"],
                    "status": status}

        if candidate_id is None:
            return {"batch_id": batch_id, "candidates": sorted(map(summary, candidates.values()),
                                                               key=lambda item: item["page_key"])}
        candidate = candidates[candidate_id]
        view = summary(candidate)
        diagnostics = candidate["diagnostics"]
        if view["status"] == "pending":
            page_key = candidate["page_key"]
            current = await wdb._draft_pages(conn, artifact_id, only_page=page_key)
            preview = [{**p, **candidate["after"]} if p["page_key"] == page_key else p for p in current]
            diagnostics = await wdb._diagnose_pages(conn, artifact_id, preview, schema, only_page=page_key)
        body_changes = _build_page_changes(candidate["after"], candidate["before"], ["body_md"])["body_md"]
        return {**view, "before": candidate["before"], "after": candidate["after"],
                "expected_updated_at": candidate["page_token"], "diagnostics": diagnostics,
                "diff_hunks": body_changes["diff_hunks"], "diff_truncated": body_changes.get("truncated", False)}


async def decide(wdb: Any, artifact_id: str, batch_id: str, candidate_id: str, user: str,
                 decision: str, expected: Any, authorize: Any) -> dict:
    async with wdb._pool.connection() as conn:
        async with conn.transaction():
            await wdb._lock_compile_start(conn, artifact_id)
            art = await wdb._lock_wiki_artifact(conn, artifact_id)
            await authorize(conn, art)
            details = await _batch(conn, artifact_id, batch_id, lock=True)
            candidate = (details.get("page_candidates") or {}).get(candidate_id)
            if candidate is None:
                raise WikiError("page_candidate_not_found")
            status = "applied" if decision == "apply" else "kept"
            page_key = candidate["page_key"]
            result = {"candidate_id": candidate_id, "page_key": page_key, "status": status}
            if details.get("state") != "completed" or candidate["status"] not in ("pending", status):
                raise WikiError("invalid_compile_state")
            if candidate["status"] == status:
                return result
            if status == "applied":
                latest_state = await wdb._compile_state(conn, artifact_id)
                if latest_state in {"preparing", "awaiting_clusters", "generating_toc", "awaiting_toc", "writing"}:
                    raise WikiError("compile_in_progress")
                schema, schema_token = await wdb._effective_draft_schema(conn, art)
                page = await _page(conn, artifact_id, page_key)
                if not _token_matches(expected, candidate["page_token"]) or not _can_apply(
                    candidate, art, schema_token, _schema_fingerprint(schema), page
                ):
                    raise WikiError("page_candidate_stale")
                after = candidate["after"]
                await conn.execute(
                    """UPDATE kb_wiki_pages SET title = %s, page_type = %s, body_md = %s,
                       frontmatter = %s::jsonb, provenance = %s::jsonb, flags = %s::jsonb,
                       updated_at = clock_timestamp(), updated_by = %s
                       WHERE artifact_id = %s AND revision = 0 AND page_key = %s""",
                    (after["title"], after["page_type"], after["body_md"], _json(after["frontmatter"]),
                     _json(after["provenance"]), _json(candidate["flags"]), user, artifact_id, page_key),
                )
                pages = await wdb._draft_pages(conn, artifact_id)
                result["diagnostics"] = await wdb._diagnose_pages(conn, artifact_id, pages, schema, only_page=page_key)
                await wdb._refresh_draft_links(conn, artifact_id, pages)
                await wdb._touch_in_conn(conn, artifact_id)
            await conn.execute(
                """UPDATE kb_artifact_batches SET details = jsonb_set(details, %s::text[],
                   (details #> %s::text[]) || jsonb_build_object('status', %s::text, 'decided_by', %s::text,
                    'decided_at', clock_timestamp()), false) WHERE batch_id = %s""",
                (["page_candidates", candidate_id], ["page_candidates", candidate_id], status, user, batch_id),
            )
            return result


async def pending_count(conn: Any, artifact_id: str, revision: int, schema_token: Any) -> int:
    cur = await conn.execute(
        """SELECT COUNT(*) AS count FROM kb_artifact_batches b
           CROSS JOIN LATERAL jsonb_each(COALESCE(b.details->'page_candidates', '{}'::jsonb)) c
           JOIN kb_wiki_pages p ON p.artifact_id = b.artifact_id AND p.revision = 0
               AND p.page_key = c.value->>'page_key' AND p.origin = 'machine'
           WHERE b.artifact_id = %s AND b.channel = 'wiki_compile' AND b.details->>'state' = 'completed'
           AND c.value->>'status' = 'pending' AND c.value->>'base_revision' = %s
           AND (c.value->>'schema_token')::timestamptz IS NOT DISTINCT FROM %s::timestamptz
           AND (c.value->>'page_token')::timestamptz = p.updated_at""",
        (artifact_id, str(revision), schema_token),
    )
    return int((await cur.fetchone())["count"])
