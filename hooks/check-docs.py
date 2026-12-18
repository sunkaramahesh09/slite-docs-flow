#!/usr/bin/env python3
"""Stop hook: reminds Claude once when app code changed but its Slite page did not.

Part of the slite-docs-flow plugin: Claude Code runs it every time Claude tries to finish.
It does nothing in a repository without docs/slite/knowledge-map.json.
It only reads git, docs/slite/ and its own notes in .git; it never edits files or calls Slite.

- A path in the map changed, and a page that covers it was neither updated nor checked since
  -> block once; Claude asks the developer about /update-docs.
- A file under one of the map's "code" folders that no page covers
  -> block once; Claude asks which page it belongs to.
- /update-docs was started on this branch and some pages are still left (for example the Claude
  limit was reached) -> block once; Claude says the docs update is not finished.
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
PULLED = "docs/slite/pulled/"


def git(*args):
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                       encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else ""


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def file_hash(path):
    return git("hash-object", path) if os.path.exists(path) else "deleted"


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
    kmap = load(MAP)
    # Pages marked "later" are planned but not written yet: nothing to keep in sync.
    everything = kmap.get("pages") or []
    pages = [p for p in everything if not p.get("later")]
    later = [p for p in everything if p.get("later")]
    code_dirs = kmap.get("code") or []  # folders whose files must be covered by some page
    branch = kmap.get("branch") or "main"
    if not pages and not code_dirs:
        return  # setup not finished yet

    # Everything that differs from where this branch left origin/main:
    # commits on the branch, uncommitted edits and new files. A moved file counts under both names.
    base = git("merge-base", "HEAD", "origin/" + branch) or "HEAD"
    changed = set(git("diff", "--name-only", "--no-renames", base).splitlines())
    changed |= set(git("ls-files", "--others", "--exclude-standard").splitlines())
    changed.discard("")

    # What /update-docs wrote down on this branch: pages done, checked and unchanged, or left.
    notes = git("rev-parse", "--git-path", "slite-docs")
    current = git("rev-parse", "--abbrev-ref", "HEAD")
    progress = load(os.path.join(notes, "progress.json"))
    marks = (progress.get("pages") or {}) if progress.get("branch") == current else {}
    titles = {p["id"]: p["title"] for p in everything}
    left = [i for i, m in marks.items() if m.get("status") == "left"]

    def handled(page):
        """Changes whenever the page is updated or checked on this branch; None if it never was."""
        page_id, file = page["id"], PAGES + page["id"] + ".md"
        mark = marks.get(page_id) or {}
        done = str(mark.get("at")) if mark.get("status") in ("done", "unchanged") else ""
        now = file_hash(file) if file in changed else ""
        if now and now == load(PULLED + page_id + ".json").get("file"):
            now = ""  # only downloaded from Slite, not updated for this change
        return now + done or None

    # For each page: which code it was last brought in line with. Code that changes later is flagged.
    seen_file = os.path.join(notes, "seen.json")
    seen = load(seen_file)
    seen = seen.get("pages", {}) if seen.get("branch") == current else {}
    stale = {}      # code file -> [page titles]
    code = {p: file_hash(p) for p in sorted(changed) if not p.startswith(("docs/slite/", ".claude/"))}
    for page in pages:
        mine = {p: h for p, h in code.items() if any(covers(pat, p) for pat in page.get("paths", []))}
        state = handled(page)
        if state and (seen.get(page["id"]) or {}).get("page") != state:
            seen[page["id"]] = {"page": state, "code": mine}  # just updated or checked
        known = seen[page["id"]]["code"] if state else {}
        for path in mine:
            if known.get(path) != mine[path]:
                stale.setdefault(path, []).append(page["title"])
    covered = [pat for p in pages + later for pat in p.get("paths", [])]
    uncovered = [p for p in code if any(p.startswith(d) for d in code_dirs) and os.path.exists(p)
                 and not any(covers(pat, p) for pat in covered)]  # code files no page covers
    if notes:
        os.makedirs(notes, exist_ok=True)
        with open(seen_file, "w", encoding="utf-8") as f:
            json.dump({"branch": current, "pages": seen}, f)

    if not stale and not uncovered and not left:
        return

    # Ask only once per set of changes: remember what we asked about.
    h = hashlib.sha256()
    for path in sorted(set(stale) | set(uncovered)):
        h.update((path + file_hash(path)).encode())
    h.update(" ".join(sorted(left)).encode())
    fingerprint = h.hexdigest()
    if notes:
        memo = os.path.join(notes, "asked")
        try:
            if open(memo).read().strip() == fingerprint:
                return
        except OSError:
            pass
        with open(memo, "w") as f:
            f.write(fingerprint)

    lines = []
    if left:
        lines.append("Docs check: the docs update on this branch is not finished.")
        lines += [f"- still to do: {titles.get(i, i)}" for i in left]
        lines.append("Tell the developer, and ask whether to continue /update-docs now.")
    if stale or uncovered:
        lines.append("Docs check: code changed but its Slite page was not updated for it.")
    for path, names in stale.items():
        lines.append(f"- {path} -> pages: {'; '.join(names)}")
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
    lines.append(
        "If your last message already asked the developer about these docs, do not ask again: just stop."
    )
    print(json.dumps({"decision": "block", "reason": "\n".join(lines)}))


if __name__ == "__main__":
    main()
