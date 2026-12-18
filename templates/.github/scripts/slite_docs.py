#!/usr/bin/env python3
"""
Keep Slite pages in the repository and publish approved changes back to Slite.

  pull ID [ID ...]            Download pages into docs/slite/pages/<id>.md (Claude Code, before editing).
                              Never overwrites edits made on this branch: it saves Slite's version next to
                              them instead, to be combined by hand and confirmed with "combined".
  combined ID [ID ...]        Say that Slite's version, saved by pull, is now included in the local edits.
  check ID [ID ...]           Exit 1 if a page was edited in Slite since the text this branch started from.
                              Edits made on this branch do not count.
  publish --base SHA|auto --head SHA [--pr-head SHA]
                              For each page file changed between the two commits: write the new text to
                              Slite, but only if the live page is the version the change was based on.
                              "auto" finds where the pull request starts, for merge, squash and rebase.
  status                      Compare every page in the map with Slite and with the code's history, and list
                              map paths that no longer exist and code no page covers. Read-only.
  progress [start|done|unchanged ID ...]
                              Remember which pages /update-docs still has to do (kept in .git, not committed).
  describe --base REF --head REF [--body FILE]
                              Print the pull request's "Slite documentation changes" section (red/green diff
                              per page), or with --body, replace that section in FILE. No Slite access needed.
                              With --body the description stays under GitHub's size limit: pages that do not
                              fit get a line count, and pages copied from Slite unchanged are only listed.
  channels                    List the workspace's channels (id, number of pages, title). Read-only.
  tree ID                     List every page under a channel or page: id, last edited, title. Read-only.
  record-ids FILE             After publish: rename docs/slite/pages/new-<name>.md to <real id>.md and put
                              the real IDs in the knowledge map, from the FILE publish wrote.

New pages: a page that does not exist in Slite yet has a knowledge-map entry and a file whose ID starts
with "new-" (for example docs/slite/pages/new-calculator-logic.md). Nothing is created until the pull
request is merged: publish then creates the page under its "parent" (default: the map's channel) with
its title and text, and the workflow records the real ID with record-ids.

docs/slite/pulled/<id>.json says which Slite version a branch pulled, so publish can tell "the change
includes the latest Slite edits" from "somebody edited Slite afterwards".
"""

import argparse
import difflib
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

VERSION = "1.2.2"  # the slite-docs-flow plugin version this file came from

API = os.environ.get("SLITE_API_BASE", "https://api.slite.com/v1").rstrip("/")
# The key is only ever sent to Slite itself, or to a local test server.
if not re.match(r"^(https://api\.slite\.com/|http://(127\.0\.0\.1|localhost)(:\d+)?/)", API + "/"):
    sys.exit("SLITE_API_BASE must be https://api.slite.com/... or a local test server.")
PAGES = "docs/slite/pages"
MAP = "docs/slite/knowledge-map.json"
PULLED = "docs/slite/pulled"
ID_RE = re.compile(r"^[A-Za-z0-9_\-]{6,64}$")


def key():
    value = os.environ.get("SLITE_API_KEY", "").strip()
    common = git("rev-parse", "--git-common-dir")  # in a git worktree, .env is in the main folder
    for path in (".env", os.path.join(os.path.dirname(os.path.abspath(common)), ".env") if common else ""):
        if value or not path or not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8"):
            name, _, v = line.strip().partition("=")
            if name == "SLITE_API_KEY":
                value = v.strip().strip("'\"")
    if not value:
        sys.exit("SLITE_API_KEY is not set. Put it in the .env file in the repository root as SLITE_API_KEY=... "
                 "(ask your Slite admin or a teammate for it, privately). On GitHub it is the repository "
                 "secret SLITE_API_KEY.")
    return value


def git(*args):
    """Output of a git command, or "" if it failed."""
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                       encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else ""


def api(method, path, body=None):
    """Call the Slite API with curl (more reliable than urllib on some networks). Returns (status, json)."""
    cmd = ["curl", "-sS", "--retry", "6", "--retry-delay", "2", "--retry-all-errors", "--max-time", "60", "-X", method,
           "-H", "@-", "-H", "Accept: application/json", "-w", "\n%{http_code}"]
    body_file = None
    if body is not None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(body, f)
            body_file = f.name
        cmd += ["-H", "Content-Type: application/json", "--data-binary", "@" + body_file]
    try:
        result = subprocess.run(cmd + [API + path], input="Authorization: Bearer " + key() + "\n",
                                capture_output=True, text=True, encoding="utf-8")
    finally:
        if body_file:
            os.unlink(body_file)
    text, _, code = result.stdout.rpartition("\n")
    try:
        return int(code), json.loads(text or "{}", strict=False)
    except ValueError:
        return int(code) if code.isdigit() else 0, {}


def is_new(page_id):
    return page_id.startswith("new-")


def check_id(page_id):
    if not ID_RE.match(page_id or ""):
        raise ValueError("invalid page ID: " + str(page_id))
    return page_id


def call(method, page_id, body=None):
    check_id(page_id)
    return api(method, "/notes/" + page_id + ("?format=md" if method == "GET" else ""), body)


# Slite adds a new download token to every image and file link each time a page is read. It is not part of
# the page: strip it, so a page with a picture does not look edited, and no token ends up in the repository.
TOKEN_RE = re.compile(r"([?&])apiToken=[^&\s)\]\"'<>]*&?")


# Slite keeps an image or file link's ID but may change the file name after it on save (for example
# /api/files/<id>/pipeline.png becomes /api/files/<id>/undefined). The ID is what finds the file, so compare
# links without the name.
FILE_NAME_RE = re.compile(r"(/api/files/[\w-]+)/[^\s)\]\"'<>?]*")


def strip_tokens(text):
    return TOKEN_RE.sub(lambda m: m.group(1) if m.group(0).endswith("&") else "", text or "") if text else text


def fetch(page_id):
    status, note = call("GET", page_id)
    if status != 200:
        raise RuntimeError("could not read page {}: HTTP {}".format(page_id, status))
    return strip_tokens(note.get("content", ""))


def path_for(page_id):
    return PAGES + "/" + page_id + ".md"  # a git path: "/" on every OS (git show rejects "\\")


def normalise(text):
    """Ignore formatting Slite may change on save: spacing, blank lines, list and emphasis markers, file names
    after a file link's ID,
    code fence labels (Slite saves a code block with no language as ```raw) and table padding
    (Slite saves `| a | b |` as `|a|b|` and `|---|` as `|--|`)."""
    lines = []
    for line in strip_tokens(text).replace("\r", "").split("\n"):
        line = FILE_NAME_RE.sub(r"\1", line)
        line = re.sub(r"^(\s*)(`{3,}|~{3,})[\w+#.-]*\s*$", r"\1\2", line)
        if line.strip().startswith("|"):
            line = re.sub(r"\s*\|\s*", "|", line.strip())
            line = re.sub(r"-{2,}", "--", line) if re.fullmatch(r"[|:\-]+", line) else line
        line = re.sub(r"^(\s*)[*+]\s", r"\1- ", line)
        line = re.sub(r"^(\s*)\d+[.)]\s", r"\g<1>1. ", line)  # Slite saves 1. 2. 3. as 1. 1. 1.
        line = re.sub(r"[*_`\\]", "", line)
        line = " ".join(line.split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def git_show(sha, path):
    result = subprocess.run(["git", "show", "{}:{}".format(sha, path)], capture_output=True, text=True,
                            encoding="utf-8")
    return result.stdout if result.returncode == 0 else None


def report(text, attention=False):
    """Print a line and add it to the job summary. With attention, also to the pull request comment."""
    print(text)
    out = os.environ.get("SLITE_ATTENTION_OUT")
    if attention and out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


def digest(text):
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()


def same(a, b):
    return a is not None and b is not None and normalise(a) == normalise(b)


def read(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def record_path(page_id):
    return PULLED + "/" + page_id + ".json"


def private(name):
    """A file inside .git: local to this checkout, never committed."""
    return os.path.join(git("rev-parse", "--git-path", "slite-docs") or ".git/slite-docs", name)


def main_refs():
    """(the default branch, where this branch left it), or (None, None) if there is no such branch yet."""
    ref = "origin/" + (load_map().get("branch") or "main")
    if not git("rev-parse", "--verify", "--quiet", ref):
        return None, None
    return ref, git("merge-base", "HEAD", ref) or ref


def pulled_here(page_id, ref):
    """The Slite version this branch pulled (its digest), or None if this branch pulled nothing."""
    mine = read(record_path(page_id))
    if not mine or (ref and git_show(ref, record_path(page_id)) == mine):
        return None
    return json.loads(mine).get("slite")


def save_record(page_id, live):
    """Remember the Slite version, and the file as pulled, so a plain download does not look like an edit."""
    blob = git("hash-object", path_for(page_id)) if same(read(path_for(page_id)), live) else ""
    write(record_path(page_id), json.dumps(
        {"slite": digest(live), "file": blob, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")


def show_difference(old, new, old_name, new_name):
    for line in difflib.unified_diff(normalise(old).split("\n"), normalise(new).split("\n"),
                                     old_name, new_name, n=0, lineterm=""):
        if not line.startswith("@@"):
            print("    " + line)


def cmd_pull(ids):
    ref, fork = main_refs()
    waiting = 0
    for page_id in ids:
        path = path_for(page_id)
        live, local = fetch(page_id), read(path)
        pulled = pulled_here(page_id, ref)
        start = git_show(fork or "HEAD", path)  # the text this branch started from
        if same(local, live):
            if not same(start, live) and pulled != digest(live):
                save_record(page_id, live)
            print("{}: already the same as Slite.".format(page_id))
            continue
        edited = local is not None and (digest(local) != pulled if pulled else not same(local, start))
        if edited:
            if pulled == digest(live) or (not pulled and same(start, live)):
                print("{}: nothing new in Slite; the edits on this branch are kept.".format(page_id))
                continue
            waiting += 1
            copy = private(page_id + ".slite.md")
            write(copy, live.rstrip() + "\n")
            print("{}: NOT overwritten, because this branch has edits. Slite's version is in {}.\n"
                  "  Add what changed in Slite to {}, keeping the edits, then run: combined {}\n"
                  "  Local file (-) and Slite (+):".format(page_id, copy, path, page_id))
            show_difference(local, live, "local", "slite")
            continue
        write(path, live.rstrip() + "\n")
        save_record(page_id, live)
        print("{}: pulled.".format(page_id))
        if local is not None:
            print("  Repository copy (-) and Slite (+). A removed line may be an approved change that was never\n"
                  "  published (its pull request was merged but the page was skipped): if so, put it back.")
            show_difference(local, live, "repository", "slite")
    return 1 if waiting else 0


def cmd_combined(ids):
    failed = 0
    for page_id in ids:
        copy = private(page_id + ".slite.md")
        saved = read(copy)
        if saved is None:
            print("{}: there is no Slite version waiting to be combined.".format(page_id))
            failed += 1
            continue
        live = fetch(page_id)
        if not same(live, saved):
            print("{}: edited in Slite again since then. Run pull again.".format(page_id))
            failed += 1
            continue
        save_record(page_id, live)
        os.unlink(copy)
        print("{}: recorded. The change now includes the latest Slite version.".format(page_id))
    return 1 if failed else 0


def slite_state(page_id, live, ref, fork):
    """matches | edited here | main is newer | changed in Slite"""
    local = read(path_for(page_id))
    if same(local, live):
        return "matches"
    if pulled_here(page_id, ref) == digest(live):
        return "edited here"
    if ref and same(git_show(ref, path_for(page_id)), live):
        return "edited here" if same(git_show(fork, path_for(page_id)), live) else "main is newer"
    return "changed in Slite"


def cmd_check(ids):
    ref, fork = main_refs()
    found = {}
    for page_id in ids:
        if is_new(page_id):
            print("{}: new page, not in Slite until the pull request is merged.".format(page_id))
            continue
        state = slite_state(page_id, fetch(page_id), ref, fork)
        found.setdefault(state, []).append(page_id)
    if found.get("edited here"):
        print("Not edited in Slite; only this branch changed them: " + ", ".join(found["edited here"]))
    if found.get("main is newer"):
        print("Updated on the default branch since this branch started (bring it into this branch): "
              + ", ".join(found["main is newer"]))
    if found.get("changed in Slite"):
        print("Changed in Slite since the repository copy (run pull): " + ", ".join(found["changed in Slite"]))
    if found.get("main is newer") or found.get("changed in Slite"):
        return 1
    print("No page needs a pull.")
    return 0


def changed_files(base, head):
    return subprocess.run(["git", "diff", "--name-only", "--no-renames", base, head, "--", PAGES],
                          capture_output=True, text=True, check=True).stdout.split()


def is_page(path):
    return os.path.dirname(path) == PAGES and path.endswith(".md")


def load_map():
    return json.load(open(MAP, encoding="utf-8")) if os.path.exists(MAP) else {"pages": []}


def children(parent):
    """Direct child pages of a channel or page: [{id, title}]."""
    notes, cursor = [], None
    while True:
        status, data = api("GET", "/notes/" + check_id(parent) + "/children"
                           + ("?cursor=" + cursor if cursor else ""))
        if status != 200:
            raise RuntimeError("could not list pages under {}: HTTP {}".format(parent, status))
        notes += data.get("notes", [])
        cursor = data.get("nextCursor")
        if not data.get("hasNextPage") or not cursor:
            return notes


def create_page(page_id, after, head_map):
    """Create a new page from its map entry. Returns (real ID or None, saved correctly)."""
    entry = next((p for p in head_map.get("pages", []) if p.get("id") == page_id), None)
    parent = (entry or {}).get("parent") or (head_map.get("channel") or {}).get("id")
    if not entry or not entry.get("title") or not parent:
        report("- `{}`: **not created**: it needs a title and a parent (or the map's channel) in "
               "the knowledge map.".format(page_id), attention=True)
        return None, False
    title = entry["title"]
    # A rerun of this job must not create the page twice: reuse a page with the same title.
    twins = [n for n in children(parent) if n.get("title", "").strip() == title.strip()]
    if twins:
        real = twins[0]["id"]
        if normalise(fetch(real)) not in ("", normalise(after)):
            report("- `{}`: **not created**: a different page called \"{}\" already exists ({}). "
                   "Rename one of them.".format(page_id, title, real), attention=True)
            return None, False
        call("PUT", real, {"markdown": after})
    else:
        status, note = api("POST", "/notes", {"title": title, "parentNoteId": check_id(parent),
                                              "markdown": after})
        real = note.get("id") if status in (200, 201) else None
        if not real:
            report("- `{}`: **failed** to create \"{}\" (HTTP {}).".format(page_id, title, status), attention=True)
            return None, False
    if normalise(fetch(real)) != normalise(after):
        report("- `{}`: created as `{}` but its text did not save correctly. Check the page in "
               "Slite; its ID is still recorded.".format(page_id, real), attention=True)
        return real, False
    report("- `{}`: **created** \"{}\" in Slite as `{}`.".format(page_id, title, real))
    return real, True


def merge_base_of(head, pr_head):
    """The commit on the default branch just before this pull request was merged.

    Merge commit and squash: the first parent. Rebase: before the first of the pull request's commits,
    which keep their author date and subject when GitHub replays them."""
    parents = git("rev-list", "--parents", "-n", "1", head).split()[1:]
    if len(parents) > 1 or not pr_head:
        return head + "^1"
    fmt = "--format=%at %s"
    start = git("merge-base", pr_head, head + "^1")
    theirs = set(git("log", "--no-merges", fmt, start + ".." + pr_head).splitlines()) if start else set()
    count = 0
    for line in git("log", "--first-parent", fmt, (start + ".." if start else "") + head).splitlines():
        if line not in theirs:
            break
        count += 1
    return "{}~{}".format(head, max(count, 1))


def publish_page(page_id, path, base, head):
    """Write one changed page to Slite. Returns True if Slite now has the approved text."""
    before, after = git_show(base, path), git_show(head, path)
    live = fetch(page_id)
    if same(live, after):
        report("- `{}`: already matches Slite; nothing to write.".format(page_id))
        return True
    # Safe to write if Slite still has the text this change started from: the copy that was on the default
    # branch, or the newer Slite version this pull request pulled and built on.
    record = git_show(head, record_path(page_id))
    if record and record == git_show(base, record_path(page_id)):
        record = None  # pulled by an earlier pull request, says nothing about this one
    built_on_live = bool(record) and json.loads(record).get("slite") == digest(live)
    if not same(live, before) and not built_on_live:
        report("- `{}`: **skipped**, the page was edited in Slite after this change was prepared. Nothing was "
               "overwritten. To publish it, ask Claude Code: \"Page {} was skipped, run /update-docs for it\"."
               .format(page_id, page_id), attention=True)
        return False
    status, _ = call("PUT", page_id, {"markdown": after})
    if status != 200:
        report("- `{}`: **failed** to write (HTTP {}).".format(page_id, status), attention=True)
        return False
    if not same(fetch(page_id), after):
        report("- `{}`: **written, but Slite's copy differs** from the approved text. Open the page in Slite and "
               "check it, then ask Claude Code: \"Page {} differs after publishing, run /update-docs for it\"."
               .format(page_id, page_id), attention=True)
        return False
    report("- `{}`: published.".format(page_id))
    return True


def cmd_publish(base, head, pr_head=None):
    if base == "auto":
        base = merge_base_of(head, pr_head)
    changed = [p for p in changed_files(base, head) if is_page(p)]
    failed = 0
    created = {}
    out = os.environ.get("SLITE_NEW_PAGES_OUT")
    head_map_text = git_show(head, MAP)
    head_map = json.loads(head_map_text) if head_map_text else {"pages": []}
    for path in changed:
        page_id = os.path.basename(path)[:-3]
        after = git_show(head, path)
        if after is None:
            if not is_new(page_id):
                report("- `{}`: its file was removed. The page is still in Slite: archive it there by hand "
                       "if it is no longer needed.".format(page_id), attention=True)
            continue
        try:
            if is_new(page_id):
                real, ok = create_page(page_id, after, head_map)
                if real:
                    created[page_id] = real
                    if out:  # after every page, so a later problem cannot lose an ID
                        write(out, json.dumps(created))
            else:
                ok = publish_page(page_id, path, base, head)
        except (RuntimeError, ValueError) as e:  # one bad page must not stop the others
            report("- `{}`: **failed**: {}. Is the page deleted, or not shared with the API key?"
                   .format(page_id, e), attention=True)
            ok = False
        if not ok:
            failed += 1
    if not changed:
        report("No page changes to publish.")
    return 1 if failed else 0


def cmd_record_ids(file):
    """Rename new-<name>.md files to their real Slite IDs and update the knowledge map."""
    created = json.load(open(file, encoding="utf-8"))
    kmap = load_map()
    for placeholder, real in created.items():
        check_id(real)
        old, new = path_for(placeholder), path_for(real)
        if os.path.exists(old):
            subprocess.run(["git", "mv", "-f", old, new], check=True)
        for entry in kmap.get("pages", []):
            if entry.get("id") == placeholder:
                entry["id"] = real
                entry.pop("parent", None)
        print("{} -> {}".format(placeholder, real))
    with open(MAP, "w", encoding="utf-8") as f:
        json.dump(kmap, f, indent=2, ensure_ascii=False)
        f.write("\n")
    subprocess.run(["git", "add", MAP], check=True)
    return 0


def cmd_channels():
    """Channels show up in search as pages with no parent, and as the first entry of every page's path."""
    channels, counts, page = {}, {}, 0
    while True:
        status, data = api("GET", "/search-notes?hitsPerPage=100&page={}".format(page))
        if status != 200:
            raise RuntimeError("could not search the workspace: HTTP {}".format(status))
        for hit in data.get("hits", []):
            parents = hit.get("parentNotes") or []
            if parents:
                channels.setdefault(parents[0]["id"], parents[0]["title"])
                counts[parents[0]["id"]] = counts.get(parents[0]["id"], 0) + 1
        page += 1
        if page >= data.get("nbPages", 1):
            break
    if not channels:
        print("No channels with pages found.")
    for cid, title in sorted(channels.items(), key=lambda kv: -counts[kv[0]]):
        print("{}\t{} pages\t{}".format(cid, counts[cid], title))
    return 0


def cmd_tree(root):
    notes, cursor = [], None
    while True:
        status, data = api("GET", "/notes/" + check_id(root) + "/children?includeDescendants=true"
                           + ("&cursor=" + cursor if cursor else ""))
        if status != 200:
            raise RuntimeError("could not list pages under {}: HTTP {}".format(root, status))
        notes += data.get("notes", [])
        cursor = data.get("nextCursor")
        if not data.get("hasNextPage") or not cursor:
            break
    for n in sorted(notes, key=lambda n: n.get("lastEditedAt") or ""):
        print("{}\t{}\t{}".format(n["id"], (n.get("lastEditedAt") or "")[:10], n.get("title", "")))
    print("{} pages".format(len(notes)))
    return 0


def covers(pattern, path):
    if pattern.endswith("/"):
        return path.startswith(pattern)
    if "*" in pattern:
        return fnmatch.fnmatch(path, pattern)
    return path == pattern


def cmd_status():
    """Facts for a check of all the docs. Whether a page is really wrong is decided by reading it."""
    ref, fork = main_refs()
    kmap = load_map()
    files = git("ls-files").splitlines()
    print("page\tSlite\tcode commits since the page was last updated\ttitle")
    for page in kmap.get("pages", []):
        page_id, paths = page.get("id") or "", page.get("paths") or []
        if page.get("later") or (is_new(page_id) and not os.path.exists(path_for(page_id))):
            slite, commits = "planned, not written yet", "-"
        else:
            if is_new(page_id):
                slite = "new, created on merge"
            else:
                try:
                    slite = slite_state(page_id, fetch(page_id), ref, fork)
                except (RuntimeError, ValueError) as e:
                    slite = "CANNOT READ ({})".format(e)
            last = git("log", "-1", "--format=%H", "--", path_for(page_id))
            commits = str(len(git("log", "--format=%h", last + "..HEAD", "--", *[":(glob)" + p + "**" if p.endswith("/")
                                  else p for p in paths]).splitlines())) if last and paths else "-"
        print("\t".join([page_id, slite, commits, page.get("title", "")]))
        if page.get("behind"):
            print("  known to be behind: " + page["behind"])
        for pattern in paths:
            if not any(covers(pattern, f) for f in files):
                print("  path no longer exists: " + pattern)
    code = kmap.get("code") or []
    loose = [f for f in files if any(f.startswith(d) for d in code)
             and not any(covers(p, f) for page in kmap.get("pages", []) for p in page.get("paths") or [])]
    if loose:
        print("Code no page covers ({}):".format(len(loose)))
        for f in loose[:50]:
            print("  " + f)
    return 0


def cmd_progress(action, ids):
    """Which pages the current docs update still has to do. The Stop hook reads the same file."""
    path, branch = private("progress.json"), git("rev-parse", "--abbrev-ref", "HEAD")
    data = json.loads(read(path) or "{}")
    if data.get("branch") != branch:
        data = {"branch": branch, "pages": {}}
    for page_id in ids:
        data["pages"][check_id(page_id)] = {"status": {"start": "left"}.get(action, action), "at": time.time()}
    if action:
        write(path, json.dumps(data, indent=2) + "\n")
    if not data["pages"]:
        print("No docs update in progress on this branch.")
    for page_id, page in data["pages"].items():
        print("{}\t{}".format(page["status"], page_id))
    return 0


START = "<!-- slite-docs:start -->"
END = "<!-- slite-docs:end -->"
# GitHub keeps a pull request description of up to 65,536 characters. It does not save a longer one, and still
# answers "200 OK". Stay well under that, leaving room for text added by hand.
ROOM = 60000


def copied_from_slite(page_id, path, base, head):
    """True if the file is exactly the Slite text this pull request downloaded: nothing new to publish."""
    record = git_show(head, record_path(page_id))
    if not record or record == git_show(base, record_path(page_id)):
        return False
    blob = json.loads(record).get("file")
    return bool(blob) and blob == git("rev-parse", "{}:{}".format(head, path))


def section(base, head, room=None):
    """Markdown for the changed pages: a heading and a red/green diff block per page.

    With room, the section stays within that many characters: a page whose diff does not fit gets a line count
    and a pointer to the Files changed tab instead."""
    base = subprocess.run(["git", "merge-base", base, head], capture_output=True, text=True,
                          check=True).stdout.strip()
    titles = {p["id"]: p["title"] for p in load_map()["pages"] if p.get("id")}
    titles.update({i: t + " (new page, created on merge)" for i, t in titles.items() if is_new(i)})
    changed = [p for p in changed_files(base, head) if is_page(p)]
    top = [START, "_This section is regenerated automatically from the page files whenever the pull request "
           "changes. Red lines are removed and green lines are added when you merge. Edits made in Slite since the "
           "last copy can show here too._", ""]
    pages, copies = [], []  # pages: (short, full) markdown for each changed page
    for path in changed:
        page_id = os.path.basename(path)[:-3]
        title = titles.get(page_id, page_id)
        if copied_from_slite(page_id, path, base, head):
            copies.append(title)
            continue
        diff = subprocess.run(["git", "diff", "-U0", "--no-renames", base, head, "--", path],
                              capture_output=True, text=True, encoding="utf-8", check=True).stdout.splitlines()
        lines = [l for l in diff if l[:1] in "+-" and not l.startswith(("+++", "---")) and l[1:].strip()]
        removed = sum(l[0] == "-" for l in lines)
        short = "\n".join(["### " + title, "", "Lines removed: {}, added: {}. Too long to show here: see the "
                           "**Files changed** tab.".format(removed, len(lines) - removed), ""])
        full = "\n".join(["### " + title, "", "```diff"] + [l[0] + " " + l[1:].strip() for l in lines] + ["```", ""])
        pages.append((short, full))
    if copies:
        pages.append(("\n".join(["### Unchanged copies of Slite pages", "", "These files are the Slite text as this "
                                 "branch downloaded it, so there is nothing new to publish for them:", ""]
                                + ["- " + t for t in copies] + [""]),) * 2)
    if not changed:
        top.append("No Slite pages are changed by this pull request.")
    used = sum(len(t) + 1 for t in top) + sum(len(short) + 1 for short, _ in pages) + len(END)
    out = list(top)
    for short, full in pages:
        if room is None or used + len(full) - len(short) <= room:
            used += len(full) - len(short)
            out.append(full)
        else:
            out.append(short)
    if room is not None and used > room:
        out = top + ["{} pages are changed, too many to list here: see the **Files changed** tab."
                     .format(len(changed))]
    out.append(END)
    return "\n".join(out)


def cmd_describe(base, head, body_file):
    if not body_file:
        print(section(base, head))
        return 0
    body = open(body_file, encoding="utf-8").read()
    if START in body and END in body:
        before, after = body[:body.index(START)], body[body.index(END) + len(END):]
    else:
        before, after = body.rstrip() + "\n\n", "\n"
    body = before + section(base, head, ROOM - len(before) - len(after)) + after
    with open(body_file, "w", encoding="utf-8") as f:
        f.write(body)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ap.add_argument("--version", action="version", version=VERSION)
    for name in ("pull", "combined", "check"):
        sub.add_parser(name).add_argument("ids", nargs="+")
    p = sub.add_parser("publish")
    p.add_argument("--base", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--pr-head")
    sub.add_parser("status")
    g = sub.add_parser("progress")
    g.add_argument("action", nargs="?", choices=["start", "done", "unchanged"])
    g.add_argument("ids", nargs="*")
    d = sub.add_parser("describe")
    d.add_argument("--base", required=True)
    d.add_argument("--head", default="HEAD")
    d.add_argument("--body")
    sub.add_parser("channels")
    sub.add_parser("tree").add_argument("id")
    sub.add_parser("record-ids").add_argument("file")
    args = ap.parse_args()
    for name in ("body", "file"):  # still right after moving to the repository root
        if getattr(args, name, None):
            setattr(args, name, os.path.abspath(getattr(args, name)))
    os.chdir(git("rev-parse", "--show-toplevel") or ".")
    if args.cmd == "combined":
        return cmd_combined(args.ids)
    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "progress":
        return cmd_progress(args.action, args.ids)
    if args.cmd == "describe":
        return cmd_describe(args.base, args.head, args.body)
    if args.cmd == "pull":
        return cmd_pull(args.ids)
    if args.cmd == "check":
        return cmd_check(args.ids)
    if args.cmd == "channels":
        return cmd_channels()
    if args.cmd == "tree":
        return cmd_tree(args.id)
    if args.cmd == "record-ids":
        return cmd_record_ids(args.file)
    return cmd_publish(args.base, args.head, args.pr_head)


if __name__ == "__main__":
    sys.exit(main())
