#!/usr/bin/env python3
"""atlas recall cue: action-cued recall over recall_when. Run: python3 scripts/test_recall_cue.py"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ATLAS = ROOT / "scripts" / "atlas.py"

PAGES: dict[str, str] = {
    "lessons/index.md": (
        "# Lessons\n\n"
        "- [Merge checks](merge-checks.md)\n"
        "- [Release notes](release-notes.md)\n"
        "- [Old merge rule](old-merge-rule.md)\n"
    ),
    "lessons/merge-checks.md": (
        "---\ntype: lesson\ntitle: Confirm required checks ran before merging\ncreated: 2026-09-01\n"
        "description: A draft pull request with zero pending checks is not green.\n"
        "recall_when:\n  - merge\n  - Release\n---\n\n## Content\n\n"
        "Before any merge, confirm the pull request is not a draft and every required check ran.\n"
    ),
    "lessons/release-notes.md": (
        "---\ntype: lesson\ntitle: Read the changelog before tagging\ncreated: 2026-09-05\n"
        "description: Tag only after the changelog names every user-visible change.\n"
        "recall_when: [release, publish]\n---\n\n## Content\n\n"
        "Before tagging a release, read the changelog and confirm each user-visible change has a line.\n"
    ),
    "lessons/old-merge-rule.md": (
        "---\ntype: lesson\ntitle: Old merge rule\ncreated: 2026-08-01\nstatus: superseded\n"
        "description: Replaced by the required-checks lesson.\n"
        "recall_when:\n  - merge\n---\n\n## Content\n\n"
        "Merge when the summary line says zero pending checks. This guidance was replaced.\n"
    ),
    "decisions/index.md": "# Decisions\n\n- [Merge policy](merge-policy.md)\n",
    "decisions/merge-policy.md": (
        "---\ntype: decision\ntitle: Merge policy\ncreated: 2026-09-10\n"
        "description: Squash merges only.\n---\n\n## Decision\n\n"
        "Every merge into main is a squash merge; this page has no recall_when key.\n"
    ),
}


def run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(ATLAS), *args], cwd=ROOT, text=True, capture_output=True)


def cue(store: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], dict]:
    result = run(["recall", "cue", *args, "--root", str(store), "--json"])
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        payload = {}
    return result, payload


def paths(payload: dict) -> list[str]:
    return [hit.get("path") for hit in payload.get("hits") or []]


def make_store(tmp: Path, name: str, schema_version: str | None = None) -> Path:
    store = tmp / name
    args = ["init", "--root", str(store), "--json"]
    if schema_version:
        args += ["--schema-version", schema_version]
    init = run(args)
    if init.returncode != 0:
        raise SystemExit(f"[FAIL] init {name}: exit={init.returncode} stderr={init.stderr!r}")
    for rel, text in PAGES.items():
        target = store / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return store


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="atlas-recall-cue-"))
    failures: list[str] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}")
        if not passed:
            failures.append(f"{name}: {detail}")

    try:
        store = make_store(tmp, "store")

        result = run(["compile", "--root", str(store), "--json"])
        payload = json.loads(result.stdout or "{}")
        check(
            "compile stays green with recall_when",
            result.returncode == 0 and payload.get("critical") == [],
            f"exit={result.returncode} critical={payload.get('critical')} warnings={payload.get('warnings')}",
        )

        result, payload = cue(store, "merge")
        check(
            "block list matches; page without the key and exit-state page stay out",
            result.returncode == 0 and paths(payload) == ["lessons/merge-checks.md"],
            f"exit={result.returncode} paths={paths(payload)} stderr={result.stderr!r}",
        )
        hit = (payload.get("hits") or [{}])[0]
        check(
            "json shape",
            payload.get("ok") is True
            and payload.get("verb") == "cue"
            and payload.get("action") == "merge"
            and payload.get("count") == 1
            and payload.get("truncated") is False
            and hit.get("type") == "lesson"
            and hit.get("title") == "Confirm required checks ran before merging"
            and hit.get("description") == "A draft pull request with zero pending checks is not green."
            and hit.get("recall_when") == ["merge", "release"],
            f"payload={payload}",
        )

        result, payload = cue(store, "release")
        check(
            "schema 1.0 flow list matches, newest created first",
            result.returncode == 0
            and paths(payload) == ["lessons/release-notes.md", "lessons/merge-checks.md"],
            f"paths={paths(payload)}",
        )

        result, payload = cue(store, "MERGE")
        check(
            "action and cues compare case-insensitively",
            payload.get("action") == "merge" and paths(payload) == ["lessons/merge-checks.md"],
            f"payload={payload}",
        )

        result, payload = cue(store, "merge", "--include-exits")
        check(
            "--include-exits reveals the superseded page",
            paths(payload) == ["lessons/merge-checks.md", "lessons/old-merge-rule.md"],
            f"paths={paths(payload)}",
        )

        result, payload = cue(store, "release", "--limit", "1")
        check(
            "--limit truncates",
            paths(payload) == ["lessons/release-notes.md"] and payload.get("truncated") is True,
            f"payload={payload}",
        )

        result, payload = cue(store, "deploy")
        check(
            "no cue is exit 0 with count 0",
            result.returncode == 0 and payload.get("ok") is True and payload.get("count") == 0,
            f"exit={result.returncode} payload={payload}",
        )

        result, payload = cue(store, "  ")
        check(
            "empty action exits 2",
            result.returncode == 2 and payload.get("ok") is False and payload.get("error"),
            f"exit={result.returncode} payload={payload}",
        )

        result, payload = cue(tmp / "missing", "merge")
        check(
            "root without a contract exits 2",
            result.returncode == 2 and payload.get("ok") is False,
            f"exit={result.returncode} payload={payload}",
        )

        text = run(["recall", "cue", "merge", "--root", str(store)])
        check(
            "text output lists path, description and tail",
            text.returncode == 0
            and "lessons/merge-checks.md\tlesson\tConfirm required checks ran before merging" in text.stdout
            and "  A draft pull request with zero pending checks is not green." in text.stdout
            and "# count=1 action=merge" in text.stdout,
            f"stdout={text.stdout!r}",
        )

        v2 = make_store(tmp, "v2", "2.0")
        result, payload = cue(v2, "publish")
        check(
            "schema 2.0 flow list matches",
            result.returncode == 0 and paths(payload) == ["lessons/release-notes.md"],
            f"exit={result.returncode} paths={paths(payload)} stderr={result.stderr!r}",
        )

        if failures:
            print("\n" + "\n".join(failures))
            return 1
        print("\nAll recall cue checks passed")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
