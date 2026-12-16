#!/usr/bin/env python3
"""Stop hook: reminds Claude once when app code changed but its Slite page did not.

Part of the slite-docs-flow plugin: Claude Code runs it every time Claude tries to finish.
It does nothing in a repository without docs/slite/knowledge-map.json.
It only reads git and docs/slite/knowledge-map.json; it never edits files or calls Slite.

- A path in the map changed, and its page in docs/slite/pages/ did not
  -> block once; Claude asks the developer about /update-docs.
- A file under one of the map's "code" folders that no page covers
  -> block once; Claude asks which page it belongs to.
- Otherwise -> do nothing, Claude stops normally.

After it has asked once about a set of changes it stays quiet, until more code changes.
"""
import fnmatch
import hashlib
import json
import os
import subprocess
import sys

MAP = "docs/slite/knowledge-map.json"
PAGES = "docs/slite/pages/"


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def covers(pattern, path):
    if pattern.endswith("/"):
        return path.startswith(pattern)
    if "*" in pattern:
        return fnmatch.fnmatch(path, pattern)
    return path == pattern


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        event = {}
    if event.get("stop_hook_active"):
        return  # already reminded in this turn: let Claude stop

    root = git("rev-parse", "--show-toplevel")
    if not root or not os.path.exists(os.path.join(root, MAP)):
        return
    os.chdir(root)
    with open(MAP) as f:
        kmap = json.load(f)
    pages = kmap.get("pages") or []
    code_dirs = kmap.get("code") or []  # folders whose files must be covered by some page
    branch = kmap.get("branch") or "main"
    if not pages:
        return  # setup not finished yet

    # Everything that differs from where this branch left origin/main:
    # commits on the branch, uncommitted edits and new files.
    base = git("merge-base", "HEAD", "origin/" + branch) or "HEAD"
    changed = set(git("diff", "--name-only", base).splitlines())
    changed |= set(git("ls-files", "--others", "--exclude-standard").splitlines())
    changed.discard("")

    stale = {}      # code file -> [page titles]
    uncovered = []  # code files no page covers
    for path in sorted(changed):
        if path.startswith(("docs/slite/", ".claude/")):
            continue
        hits = [p for p in pages if any(covers(pat, path) for pat in p.get("paths", []))]
        if hits:
            if not any(PAGES + p["id"] + ".md" in changed for p in hits):
                stale[path] = [p["title"] for p in hits]
        elif any(path.startswith(d) for d in code_dirs):
            uncovered.append(path)

    if not stale and not uncovered:
        return

    # Ask only once per set of changes: remember what we asked about.
    flagged = sorted(set(stale) | set(uncovered))
    h = hashlib.sha256()
    for path in flagged:
        h.update(path.encode())
        h.update(git("hash-object", path).encode() if os.path.exists(path) else b"deleted")
    fingerprint = h.hexdigest()
    memo = git("rev-parse", "--git-path", "claude-docs-check")
    if memo:
        try:
            if open(memo).read().strip() == fingerprint:
                return
        except OSError:
            pass
        with open(memo, "w") as f:
            f.write(fingerprint)

    lines = ["Docs check: code changed but its Slite page was not updated."]
    for path, titles in stale.items():
        lines.append(f"- {path} -> pages: {'; '.join(titles)}")
    for path in uncovered:
        lines.append(f"- {path} is not covered by any Slite page in {MAP}")
    lines.append("")
    if stale:
        lines.append("Ask the developer in one short question whether to run /update-docs now.")
    if uncovered:
        lines.append(
            "For files no page covers, ask whether to add them to an existing page's paths, "
            "create a new Slite page for them, or leave them undocumented."
        )
    lines.append(
        "Do not edit any docs until the developer answers. If they say no docs are needed, just stop."
    )
    print(json.dumps({"decision": "block", "reason": "\n".join(lines)}))


if __name__ == "__main__":
    main()
