"""Defaults, resource limits and stage dependencies for Wiki compilation."""
from __future__ import annotations

from .wiki_schema import WikiCompileConfig


CLUSTER_ALGORITHM_VERSION = 1
MAX_UNITS = 30_000
PAGE_INPUT_CHARS = 64_000
UNIT_INPUT_CHARS = 800

CONFIG_LIMITS = {
    "cluster.assignment_threshold": (-1, 1),
    "cluster.merge_threshold": (-1, 1),
    "cluster.max_cluster_size": (1, 500),
    "toc_top_clusters": (1, 300),
    "toc_target_pages": (1, 200),
    "writing_units_per_cluster": (1, 64),
    "pages_per_batch": (1, 100),
    "special_page_limits.glossary": (1, 200),
    "special_page_limits.open_question": (1, 200),
}
DEFAULT_COMPILE_CONFIG = WikiCompileConfig().model_dump()


def compile_config(value: dict | None) -> dict:
    config = WikiCompileConfig.model_validate(value or {}).model_dump()
    for field, (minimum, maximum) in CONFIG_LIMITS.items():
        section, _, key = field.partition(".")
        item = config[section][key] if key else config[section]
        if item is not None and not minimum <= item <= maximum:
            raise ValueError(f"{field} 必须介于 {minimum} 和 {maximum} 之间")
    return config


def earliest_stage(previous: dict, current: dict, *, directory_changed: bool = False) -> str:
    if previous["cluster"] != current["cluster"]:
        return "clustering"
    if directory_changed or any(previous[key] != current[key] for key in ("toc_top_clusters", "toc_target_pages")):
        return "toc_generation"
    return "writing_pages"


def source_scopes(rows: list[dict]) -> dict[str, list[str]]:
    return {str(row["kb_id"]): sorted((row.get("scope") or {}).get("directories") or [])
            for row in sorted(rows, key=lambda row: str(row["kb_id"]))}
