#!/usr/bin/env python3
"""Split a trace-matrix.sh output into kp-audit-alignment's units (its step 2).

Usage: units.py <matrix.json> --clone <owner/repo>=<path> ... [--contract REQ-<AREA>-<nnn>]
                [--max-files <n>]

One unit per REQ area per owning repo. A unit's items are the covered items of its REQs
(only that REQ's with --contract); its paths are the files those items' merged PRs changed
plus their `code:` paths (a directory expands to the files under it), as they exist at the
repo's `shas` commit, read from the clone's `origin` tree at that commit. Each `untraced`
path joins the unit of the same repo whose paths share its longest directory prefix (a tie
goes to the first unit by area); a path sharing no directory with any unit is not audited.
The matrix's `noSpecRef` items are not audited either.

Prints one JSON object:
  {"units": [{"area", "repo", "sha", "cacheKey", "pathsHash", "reqs", "uncovered", "items",
              "paths", "untraced", "parts": [{"key", "paths", "untraced", "pathsHash"}]}],
   "notAudited": {"paths": {"owner/repo": [...]}, "items": ["owner/repo#n", ...]}}
`cacheKey` names the unit's cache file: the area, `<AREA>-M<n>` for a milestone unit, the
REQ id for a contract unit — a unit holding fewer items must not reuse a wider unit's
description. `pathsHash` is the sha256 of the unit's sorted paths and untraced paths: the
cache is valid only for the path list it was built from, so a new `code:` line or untraced
paths joining differently (an --area run joins more than an --all run) make it stale.

`parts` splits a unit's files — the distinct paths in its `paths` and `untraced` — so no
reconstruction reads more than --max-files <n> of them (default 40). A unit of at most `n`
files, one with no files included, has one part: `key` the unit's `cacheKey`, `paths` and
`untraced` sorted copies of the unit's lists, `pathsHash` the unit's own, so an existing
cache file stays valid. A larger unit is partitioned deterministically: its files are
grouped by `posixpath.dirname` (the root is the group ""), a path in both lists counted
once as a `paths` file; the groups are taken in sorted order, files sorted within each,
with one open part. A group of at most `n` files joins the open part when it fits, else
the open part closes and the group opens a new one; a larger group first closes the open
part (when it holds anything), then each full run of `n` files is a part of its own and
the remainder opens the next part. The last open part closes at the end. Keys are
`<cacheKey>.p1`, `<cacheKey>.p2`, … in creation order; each part's `paths` and `untraced`
are its files split by origin, both sorted, and its `pathsHash` is the unit's formula on
its own two lists. The unit-level `paths`, `untraced` and `pathsHash` do not change.

Exit: 0 ok · 1 a git read failed · 2 bad arguments (an unknown --contract id included,
or --max-files below 1).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import subprocess
import sys

GIT_TIMEOUT_SECONDS = 60
DEFAULT_MAX_FILES = 40
REQ_ID = re.compile(r"REQ-([A-Z]+)-\d{3}")


def fail(message: str, code: int) -> None:
    print(f"units.py: {message}", file=sys.stderr)
    sys.exit(code)


def tree_files(clone: str, sha: str) -> set[str]:
    command = ["git", "-C", clone, "ls-tree", "-r", "--name-only", sha]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        fail(f"{' '.join(command)} timed out after {GIT_TIMEOUT_SECONDS}s", 1)
    if result.returncode != 0:
        fail(f"{' '.join(command)} failed: {result.stderr.strip()}", 1)
    return set(result.stdout.splitlines())


def code_files(code_path: str, tree: set[str]) -> set[str]:
    path = code_path.strip("/")
    if path in tree:
        return {path}
    return {file for file in tree if file.startswith(path + "/")}


def shared_directories(path: str, other: str) -> int:
    """How many leading directory components the two paths' directories share."""
    count = 0
    for mine, theirs in zip(posixpath.dirname(path).split("/"), posixpath.dirname(other).split("/")):
        if not mine or mine != theirs:
            break
        count += 1
    return count


def paths_hash(paths: list[str], untraced: list[str]) -> str:
    path_list = "\n".join(sorted(paths)) + "\n--untraced--\n" + "\n".join(sorted(untraced))
    return hashlib.sha256(path_list.encode()).hexdigest()


def split_files(files: list[str], max_files: int) -> list[list[str]]:
    """Partition sorted-by-directory files into runs of at most max_files (module docstring)."""
    groups: dict[str, list[str]] = {}
    for path in files:
        groups.setdefault(posixpath.dirname(path), []).append(path)
    closed: list[list[str]] = []
    open_part: list[str] = []
    for directory in sorted(groups):
        group = sorted(groups[directory])
        if len(group) <= max_files:
            if len(open_part) + len(group) > max_files:
                closed.append(open_part)
                open_part = []
            open_part = open_part + group
            continue
        if open_part:
            closed.append(open_part)
        full_runs = len(group) // max_files * max_files
        closed.extend(group[start:start + max_files] for start in range(0, full_runs, max_files))
        open_part = group[full_runs:]
    if open_part:
        closed.append(open_part)
    return closed


def unit_parts(unit: dict, max_files: int) -> list[dict]:
    traced = set(unit["paths"])
    files = traced | set(unit["untraced"])
    if len(files) <= max_files:
        return [{"key": unit["cacheKey"], "paths": sorted(unit["paths"]),
                 "untraced": sorted(unit["untraced"]), "pathsHash": unit["pathsHash"]}]
    parts = []
    for index, part_files in enumerate(split_files(sorted(files), max_files), start=1):
        paths = sorted(path for path in part_files if path in traced)
        untraced = sorted(path for path in part_files if path not in traced)
        parts.append({"key": f"{unit['cacheKey']}.p{index}", "paths": paths,
                      "untraced": untraced, "pathsHash": paths_hash(paths, untraced)})
    return parts


def build_units(matrix: dict, clones: dict[str, str], contract: str | None,
                max_files: int) -> dict:
    scope = matrix["scope"]
    covered, uncovered = matrix["covered"], matrix["uncovered"]
    if contract:
        if contract not in covered and contract not in uncovered:
            fail(f"{contract} is not a requirement in this matrix", 2)
        covered = {contract: covered[contract]} if contract in covered else {}
        uncovered = [contract] if contract in uncovered else []

    grouped: dict[tuple[str, str], dict] = {}

    def unit_for(req: str, repo: str) -> dict:
        area = REQ_ID.fullmatch(req).group(1)
        return grouped.setdefault((area, repo), {
            "area": area, "repo": repo, "reqs": [], "uncovered": [], "items": {}})

    for req, entry in covered.items():
        unit = unit_for(req, entry["repo"])
        unit["reqs"].append(req)
        for record in entry["items"]:
            unit["items"][record["item"]] = record
    for req in uncovered:
        area = REQ_ID.fullmatch(req).group(1)
        unit = unit_for(req, matrix["areas"][area])
        unit["reqs"].append(req)
        unit["uncovered"].append(req)

    trees = {}
    for repo in {repo for _, repo in grouped}:
        if repo not in clones:
            fail(f"no --clone for {repo}", 2)
        trees[repo] = tree_files(clones[repo], matrix["shas"][repo])

    units = []
    for (area, repo), unit in sorted(grouped.items()):
        tree = trees[repo]
        paths = set()
        for record in unit["items"].values():
            paths.update(file for file in record["files"] if file in tree)
            for code_path in record["code"]:
                paths.update(code_files(code_path, tree))
        if contract:
            cache_key = contract
        elif scope["kind"] == "milestone":
            cache_key = f"{area}-{scope['value']}"
        else:
            cache_key = area
        units.append({
            "area": area, "repo": repo, "sha": matrix["shas"][repo], "cacheKey": cache_key,
            "reqs": sorted(unit["reqs"]), "uncovered": sorted(unit["uncovered"]),
            "items": sorted(unit["items"]), "paths": sorted(paths), "untraced": []})

    not_audited: dict[str, list[str]] = {}
    for repo, paths in matrix["untraced"].items():
        candidates = [unit for unit in units if unit["repo"] == repo and unit["paths"]]
        for path in paths:
            best, best_shared = None, 0
            for unit in candidates:
                shared = max(shared_directories(path, other) for other in unit["paths"])
                if shared > best_shared:
                    best, best_shared = unit, shared
            if best is None:
                not_audited.setdefault(repo, []).append(path)
            else:
                best["untraced"].append(path)

    for unit in units:
        unit["pathsHash"] = paths_hash(unit["paths"], unit["untraced"])
        unit["parts"] = unit_parts(unit, max_files)

    return {"units": units,
            "notAudited": {"paths": not_audited, "items": matrix.get("noSpecRef", [])}}


def main() -> int:
    parser = argparse.ArgumentParser(prog="units.py")
    parser.add_argument("matrix")
    parser.add_argument("--clone", action="append", default=[], metavar="<owner/repo>=<path>")
    parser.add_argument("--contract")
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES, metavar="<n>")
    args = parser.parse_args()
    if args.max_files < 1:
        fail(f"--max-files takes a whole number of at least 1, not {args.max_files}", 2)
    if args.contract and not REQ_ID.fullmatch(args.contract):
        fail(f"--contract takes a REQ-<AREA>-<nnn> id, not {args.contract}", 2)
    clones = {}
    for pair in args.clone:
        repo, separator, path = pair.partition("=")
        if not separator or not repo or not path:
            fail(f"--clone takes <owner/repo>=<path>, not {pair}", 2)
        clones[repo] = path
    with open(args.matrix, encoding="utf-8") as handle:
        matrix = json.load(handle)
    print(json.dumps(build_units(matrix, clones, args.contract, args.max_files), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
