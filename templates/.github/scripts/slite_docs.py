#!/usr/bin/env python3
"""
Keep Slite pages in the repository and publish approved changes back to Slite.

  pull ID [ID ...]            Download pages into docs/slite/pages/<id>.md (Claude Code, before editing).
  check ID [ID ...]           Exit 1 if a page in Slite differs from the repository copy.
  publish --base SHA --head SHA
                              For each page file changed between the two commits: write the new text to
                              Slite, but only if the live page still matches the "before" text at --base.
  describe --base REF --head REF [--body FILE]
                              Print the pull request's "Slite documentation changes" section (red/green diff
                              per page), or with --body, replace that section in FILE. No Slite access needed.
  channels                    List the workspace's channels (id, number of pages, title). Read-only.
  tree ID                     List every page under a channel or page: id, last edited, title. Read-only.
  record-ids FILE             After publish: rename docs/slite/pages/new-<name>.md to <real id>.md and put
                              the real IDs in the knowledge map, from the FILE publish wrote.

New pages: a page that does not exist in Slite yet has a knowledge-map entry and a file whose ID starts
with "new-" (for example docs/slite/pages/new-calculator-logic.md). Nothing is created until the pull
request is merged: publish then creates the page under its "parent" (default: the map's channel) with
its title and text, and the workflow records the real ID with record-ids.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

API = os.environ.get("SLITE_API_BASE", "https://api.slite.com/v1").rstrip("/")
# The key is only ever sent to Slite itself, or to a local test server.
if not re.match(r"^(https://api\.slite\.com/|http://(127\.0\.0\.1|localhost)(:\d+)?/)", API + "/"):
    sys.exit("SLITE_API_BASE must be https://api.slite.com/... or a local test server.")
PAGES = "docs/slite/pages"
MAP = "docs/slite/knowledge-map.json"
ID_RE = re.compile(r"^[A-Za-z0-9_\-]{6,64}$")


def key():
    value = os.environ.get("SLITE_API_KEY", "").strip()
    if not value and os.path.exists(".env"):
        for line in open(".env", encoding="utf-8"):
            name, _, v = line.strip().partition("=")
            if name == "SLITE_API_KEY":
                value = v.strip().strip("'\"")
    if not value:
        sys.exit("SLITE_API_KEY is not set.")
    return value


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
                                capture_output=True, text=True)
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


def fetch(page_id):
    status, note = call("GET", page_id)
    if status != 200:
        raise RuntimeError("could not read page {}: HTTP {}".format(page_id, status))
    return note.get("content", "")


def path_for(page_id):
    return os.path.join(PAGES, page_id + ".md")


def normalise(text):
    """Ignore formatting Slite may change on save: spacing, blank lines, list and emphasis markers,
    code fence labels (Slite saves a code block with no language as ```raw) and table padding
    (Slite saves `| a | b |` as `|a|b|` and `|---|` as `|--|`)."""
    lines = []
    for line in text.replace("\r", "").split("\n"):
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
    result = subprocess.run(["git", "show", "{}:{}".format(sha, path)], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def report(text):
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


def cmd_pull(ids):
    os.makedirs(PAGES, exist_ok=True)
    for page_id in ids:
        content = fetch(page_id)
        with open(path_for(page_id), "w", encoding="utf-8") as f:
            f.write(content.rstrip() + "\n")
        print("pulled", page_id)
    return 0


def cmd_check(ids):
    stale = []
    for page_id in ids:
        if is_new(page_id):
            print("{}: new page, not in Slite until the pull request is merged.".format(page_id))
            continue
        local = open(path_for(page_id), encoding="utf-8").read() if os.path.exists(path_for(page_id)) else ""
        if normalise(fetch(page_id)) != normalise(local):
            stale.append(page_id)
    if stale:
        print("Changed in Slite since the repository copy: " + ", ".join(stale))
        return 1
    print("All pages match Slite.")
    return 0


def changed_files(base, head):
    return subprocess.run(["git", "diff", "--name-only", base, head, "--", PAGES],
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
               "the knowledge map.".format(page_id))
        return None, False
    title = entry["title"]
    # A rerun of this job must not create the page twice: reuse a page with the same title.
    same = [n for n in children(parent) if n.get("title", "").strip() == title.strip()]
    if same:
        real = same[0]["id"]
        if normalise(fetch(real)) not in ("", normalise(after)):
            report("- `{}`: **not created**: a different page called \"{}\" already exists ({}). "
                   "Rename one of them.".format(page_id, title, real))
            return None, False
        call("PUT", real, {"markdown": after})
    else:
        status, note = api("POST", "/notes", {"title": title, "parentNoteId": check_id(parent),
                                              "markdown": after})
        real = note.get("id") if status in (200, 201) else None
        if not real:
            report("- `{}`: **failed** to create \"{}\" (HTTP {}).".format(page_id, title, status))
            return None, False
    if normalise(fetch(real)) != normalise(after):
        report("- `{}`: created as `{}` but its text did not save correctly. Check the page in "
               "Slite; its ID is still recorded.".format(page_id, real))
        return real, False
    report("- `{}`: **created** \"{}\" in Slite as `{}`.".format(page_id, title, real))
    return real, True


def cmd_publish(base, head):
    changed = [p for p in changed_files(base, head) if is_page(p)]
    failed = 0
    created = {}
    head_map_text = git_show(head, MAP)
    head_map = json.loads(head_map_text) if head_map_text else {"pages": []}
    for path in changed:
        page_id = os.path.basename(path)[:-3]
        before, after = git_show(base, path), git_show(head, path)
        if after is None:
            report("- `{}`: file removed; Slite page left as it is.".format(page_id))
            continue
        if is_new(page_id):
            real, ok = create_page(page_id, after, head_map)
            if real:
                created[page_id] = real
            if not ok:
                failed += 1
            continue
        live = fetch(page_id)
        if normalise(live) == normalise(after):
            report("- `{}`: already matches Slite; nothing to write.".format(page_id))
            continue
        if before is not None and normalise(live) != normalise(before):
            report("- `{}`: **skipped**, the page was edited in Slite after this change was prepared. "
                   "Pull it again and redo the change.".format(page_id))
            failed += 1
            continue
        status, _ = call("PUT", page_id, {"markdown": after})
        if status != 200 or normalise(fetch(page_id)) != normalise(after):
            report("- `{}`: **failed** to write (HTTP {}).".format(page_id, status))
            failed += 1
            continue
        report("- `{}`: published.".format(page_id))
    if not changed:
        report("No page changes to publish.")
    out = os.environ.get("SLITE_NEW_PAGES_OUT")
    if out and created:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(created, f)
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


START = "<!-- slite-docs:start -->"
END = "<!-- slite-docs:end -->"


def section(base, head):
    """Markdown for the changed pages: a heading and a red/green diff block per page."""
    base = subprocess.run(["git", "merge-base", base, head], capture_output=True, text=True,
                          check=True).stdout.strip()
    titles = {p["id"]: p["title"] for p in load_map()["pages"] if p.get("id")}
    titles.update({i: t + " (new page, created on merge)" for i, t in titles.items() if is_new(i)})
    changed = [p for p in changed_files(base, head) if is_page(p)]
    out = [START, "_This section is regenerated automatically from the page files whenever the pull request "
           "changes. Red lines are the current text in Slite; green lines are what merging writes._", ""]
    for path in changed:
        page_id = os.path.basename(path)[:-3]
        diff = subprocess.run(["git", "diff", "-U0", base, head, "--", path],
                              capture_output=True, text=True, check=True).stdout.splitlines()
        lines = [l for l in diff if l[:1] in "+-" and not l.startswith(("+++", "---")) and l[1:].strip()]
        out += ["### " + titles.get(page_id, page_id), "", "```diff"]
        out += [l[0] + " " + l[1:].strip() for l in lines] + ["```", ""]
    if not changed:
        out.append("No Slite pages are changed by this pull request.")
    out.append(END)
    return "\n".join(out)


def cmd_describe(base, head, body_file):
    text = section(base, head)
    if not body_file:
        print(text)
        return 0
    body = open(body_file, encoding="utf-8").read()
    if START in body and END in body:
        body = body[:body.index(START)] + text + body[body.index(END) + len(END):]
    else:
        body = body.rstrip() + "\n\n" + text + "\n"
    with open(body_file, "w", encoding="utf-8") as f:
        f.write(body)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pull", "check"):
        sub.add_parser(name).add_argument("ids", nargs="+")
    p = sub.add_parser("publish")
    p.add_argument("--base", required=True)
    p.add_argument("--head", required=True)
    d = sub.add_parser("describe")
    d.add_argument("--base", required=True)
    d.add_argument("--head", default="HEAD")
    d.add_argument("--body")
    sub.add_parser("channels")
    sub.add_parser("tree").add_argument("id")
    sub.add_parser("record-ids").add_argument("file")
    args = ap.parse_args()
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
    return cmd_publish(args.base, args.head)


if __name__ == "__main__":
    sys.exit(main())
