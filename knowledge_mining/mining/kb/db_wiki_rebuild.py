"""Stage and atomically install the pages and directory of a full Wiki rebuild."""
from __future__ import annotations

from typing import Any

from .db_wiki import WikiDB, WikiError, _json, compute_page_edges
from .db_wiki_toc import rebuilt_tree, upsert_draft_toc
from .wiki_validation import wiki_page_targets


def rebuild_base(artifact: dict[str, Any], toc_updated_at: Any = None) -> dict[str, Any]:
    return {
        "revision": int(artifact["current_revision"]),
        "draft_open": bool(artifact["draft_open"]),
        "updated_at": str(artifact["updated_at"]),
        "toc_updated_at": str(toc_updated_at) if toc_updated_at is not None else None,
    }


async def stage_rebuild_page(pool: Any, artifact_id: str, batch_id: str,
                             page: dict[str, Any]) -> str:
    async with pool.connection() as conn:
        async with conn.transaction():
            await WikiDB._require_compile_writing(conn, artifact_id, batch_id)
            cur = await conn.execute(
                """INSERT INTO kb_wiki_compile_pages (batch_id, page_key, page_json)
                   VALUES (%s, %s, %s::jsonb)
                   ON CONFLICT (batch_id, page_key) DO NOTHING""",
                (batch_id, page["page_key"], _json(page)),
            )
            return "written" if cur.rowcount else "conflict"


async def finish_rebuild(pool: Any, artifact_id: str, batch_id: str, actor: str, *,
                         result: dict[str, Any] | None = None) -> str:
    """Record a partial result or apply the staged result to the current draft."""
    async with pool.connection() as conn:
        async with conn.transaction():
            await WikiDB._lock_compile_start(conn, artifact_id)
            artifact = await WikiDB._lock_wiki_artifact(conn, artifact_id)
            cur = await conn.execute(
                """SELECT details FROM kb_artifact_batches
                   WHERE artifact_id = %s AND batch_id = %s AND channel = 'wiki_compile'
                   FOR UPDATE""",
                (artifact_id, batch_id),
            )
            row = await cur.fetchone()
            details = (row or {}).get("details") or {}
            expected = "writing" if result is not None else "awaiting_rebuild_apply"
            if not details.get("rebuild") or details.get("state") != expected:
                raise WikiError("invalid_compile_state")
            cur = await conn.execute("SELECT updated_at FROM kb_wiki_tocs WHERE artifact_id = %s", (artifact_id,))
            toc = await cur.fetchone()
            if rebuild_base(artifact, (toc or {}).get("updated_at")) != (result or details).get("rebuild_base"):
                raise WikiError("stale_artifact")
            if result is not None and result["failed_toc_pages"]:
                await _save_result(conn, batch_id, {**result, "state": "awaiting_rebuild_apply",
                                                    "phase": "awaiting_rebuild_apply"})
                return "awaiting_rebuild_apply"

            final = {**details, **(result or {})}
            manifest = await _replace_draft_pages(conn, artifact, batch_id, actor)
            await upsert_draft_toc(conn, artifact_id, rebuilt_tree(final["toc_candidate"], manifest),
                                   updated_by=actor)
            broken = await _refresh_links(conn, artifact_id, manifest)
            await conn.execute(
                "UPDATE kb_artifacts SET draft_open = TRUE, updated_at = clock_timestamp() WHERE artifact_id = %s",
                (artifact_id,),
            )
            await _save_result(conn, batch_id, {
                **(result or {}),
                "state": "completed", "phase": "completed",
                "stats": {**final["stats"], "broken_links": broken},
            }, row_count=final["stats"]["pages_written"])
            await conn.execute("DELETE FROM kb_wiki_compile_pages WHERE batch_id = %s", (batch_id,))
            return "completed"


async def _replace_draft_pages(conn: Any, artifact: dict[str, Any], batch_id: str,
                               actor: str) -> list[dict[str, Any]]:
    artifact_id = artifact["artifact_id"]
    draft_open = artifact["draft_open"]
    await conn.execute(
        """DELETE FROM kb_wiki_pages
           WHERE artifact_id = %s AND revision = 0 AND (NOT %s OR origin = 'machine')""",
        (artifact_id, draft_open),
    )
    if not draft_open:
        await conn.execute(
            """INSERT INTO kb_wiki_pages
               (artifact_id, revision, page_key, title, page_type, frontmatter, body_md,
                origin, provenance, flags, ordinal, updated_at, updated_by)
               SELECT artifact_id, 0, page_key, title, page_type, frontmatter, body_md,
                      origin, provenance, flags, ordinal, updated_at, updated_by
               FROM kb_wiki_pages WHERE artifact_id = %s AND revision = %s AND origin = 'manual'""",
            (artifact_id, artifact["current_revision"]),
        )
    await conn.execute(
        """INSERT INTO kb_wiki_pages
           (artifact_id, revision, page_key, title, page_type, frontmatter, body_md,
            origin, provenance, flags, ordinal, updated_by)
           SELECT %s, 0, stage.page_key, page.title, page.page_type, page.frontmatter, page.body_md,
                  'machine', page.provenance, page.flags, page.ordinal, %s
           FROM kb_wiki_compile_pages AS stage
           CROSS JOIN LATERAL jsonb_to_record(stage.page_json) AS page(
               title text, page_type text, frontmatter jsonb, body_md text,
               provenance jsonb, flags jsonb, ordinal integer)
           WHERE stage.batch_id = %s""",
        (artifact_id, actor, batch_id),
    )
    if not draft_open:
        snapshot = await WikiDB._revision_snapshot(conn, artifact_id, artifact["current_revision"])
        await WikiDB._write_schema(conn, artifact_id, WikiDB._snapshot_schema(snapshot), actor)
    cur = await conn.execute(
        """SELECT page_key, title, page_type, frontmatter, origin, ordinal
           FROM kb_wiki_pages WHERE artifact_id = %s AND revision = 0 ORDER BY ordinal, page_key""",
        (artifact_id,),
    )
    return await cur.fetchall()


async def _refresh_links(conn: Any, artifact_id: str, manifest: list[dict[str, Any]]) -> int:
    targets = wiki_page_targets(manifest)
    await conn.execute("DELETE FROM kb_wiki_page_links WHERE artifact_id = %s AND revision = 0", (artifact_id,))
    broken = 0
    async with conn.cursor("wiki_rebuild_bodies") as cur:
        await cur.execute(
            "SELECT page_key, body_md FROM kb_wiki_pages WHERE artifact_id = %s AND revision = 0",
            (artifact_id,),
        )
        while pages := await cur.fetchmany(16):
            edges = compute_page_edges(pages, targets=targets)
            broken += sum(edge["status"] == "broken" for edge in edges)
            await WikiDB._insert_links(conn, artifact_id, 0, edges)
    return broken


async def _save_result(conn: Any, batch_id: str, patch: dict[str, Any], *,
                       row_count: int | None = None) -> None:
    await conn.execute(
        """UPDATE kb_artifact_batches SET details = details || %s::jsonb,
                  row_count = COALESCE(%s, row_count) WHERE batch_id = %s""",
        (_json(patch), row_count, batch_id),
    )
