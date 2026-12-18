"""atlas recall cue: pages to re-read before an action (read-only)."""

from __future__ import annotations

import json
import sys
from typing import Any

from ..core import graph as core
from ..core.index_location import warning_text
from ..core.paths import store_root
from ..core.projection import ProjectedPage
from ..core.retrieve import is_visible

CUE_FIELD = "recall_when"


def normalise_action(value: Any) -> str:
    return " ".join(str(value or "").split()).strip("'\"").lower()


def cue_values(value: Any) -> list[str]:
    """Normalised cues from ``recall_when``.

    Accepts a YAML list, a single scalar, or the flow-list string
    ``"[merge, release]"`` that the schema 1.0 frontmatter reader keeps as text.
    """
    if isinstance(value, list):
        items: list[Any] = value
    elif isinstance(value, str):
        text = value.strip()
        if text.startswith("[") and text.endswith("]"):
            items = text[1:-1].split(",")
        else:
            items = [text]
    else:
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, (dict, list)):
            continue
        cue = normalise_action(item)
        if cue and cue not in out:
            out.append(cue)
    return out


def _hit(page: ProjectedPage, cues: list[str]) -> dict[str, Any]:
    meta = page.meta
    hit: dict[str, Any] = {
        "path": page.path,
        "type": core.normalise_text(meta.get("type")) or "",
        "title": page.title,
        "description": page.description or core.normalise_text(meta.get("description")) or "",
        "recall_when": cues,
    }
    for key in ("kva", "status", "created"):
        text = core.normalise_text(meta.get(key))
        if text:
            hit[key] = text
    return hit


def query_cue(
    pages: list[ProjectedPage], action: str, *, include_exits: bool = False, limit: int | None = None
) -> dict[str, Any]:
    hits: list[dict[str, Any]] = []
    for page in pages:
        if not is_visible(page, include_exits):
            continue
        cues = cue_values(page.meta.get(CUE_FIELD))
        if action in cues:
            hits.append(_hit(page, cues))
    # Newest first by created date, then path, so the freshest guidance leads.
    hits.sort(key=lambda h: h["path"])
    hits.sort(key=lambda h: h.get("created") or "", reverse=True)
    truncated = False
    if limit is not None and len(hits) > limit:
        hits = hits[:limit]
        truncated = True
    return {"hits": hits, "truncated": truncated}


def _dump(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(payload: dict[str, Any], error: str, as_json: bool) -> int:
    payload.update({"ok": False, "error": error, "count": 0})
    if as_json:
        _dump(payload)
    else:
        print(f"atlas recall cue - FAIL: {error}")
    return 2


def run_cue(root: str | None, action: str, limit: int | None, include_exits: bool, as_json: bool) -> int:
    r = store_root(root)
    want = normalise_action(action)
    payload: dict[str, Any] = {"ok": True, "root": str(r), "verb": "cue", "action": want}
    if not want:
        return _fail(payload, "action must be a non-empty word, for example: merge", as_json)
    try:
        source = core.load_source(r)
    except core.GraphError as e:
        return _fail(payload, str(e), as_json)
    result = query_cue(source["pages"], want, include_exits=include_exits, limit=limit)
    hits = result["hits"]
    payload.update(
        {
            "count": len(hits),
            "hits": hits,
            "truncated": result["truncated"],
            "corpus_digest": source.get("corpus_digest"),
            "fast_path": bool(source.get("fast_path")),
        }
    )
    if source.get("warnings"):
        payload["warnings"] = list(source["warnings"])
    if as_json:
        _dump(payload)
        return 0
    for item in payload.get("warnings") or []:
        print(f"warning: {warning_text(item)}", file=sys.stderr)
    for hit in hits:
        state = " ".join(f"{k}={hit[k]}" for k in ("kva", "status") if hit.get(k))
        line = f"{hit['path']}\t{hit['type'] or '-'}\t{hit['title']}"
        print(line + (f"\t{state}" if state else ""))
        if hit["description"]:
            print(f"  {hit['description']}")
    tail = f"count={len(hits)} action={want}"
    if result["truncated"]:
        tail += " truncated=true"
    print(f"# {tail}")
    return 0
