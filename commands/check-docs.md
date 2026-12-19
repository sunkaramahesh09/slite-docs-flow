---
description: Check all Slite pages against today's code, at any time, and list the ones that are behind
argument-hint: "[a page or part of the app; empty checks everything]"
---

Check whether the Slite documentation is still right. This command only looks and makes a list. It changes no
page text and writes nothing to Slite. Use it for old docs, or after work that was merged without docs.

If `docs/slite/knowledge-map.json` does not exist, suggest `/setup-slite-docs` and stop. Then do step 0 of
`/update-docs` (script version, Python, Slite key). If the repository's script is older, ask to update it first.

1. `git fetch origin`. The check is about the default branch: if the current branch is another one or is behind,
   say so and ask before going on.
2. Run `python3 .github/scripts/slite_docs.py status`. For each page it shows whether Slite matches the copy, how
   many commits changed its code since the page was last updated, paths that no longer exist, and code that no
   page covers. With an argument ($ARGUMENTS), look only at those pages.
3. Read the pages against today's code, those with the most code changes first. The numbers only say where to
   look: the text is the real check. If a page changed in Slite, use the Slite version. For many pages, ask
   whether to check everything or one part of the app.
4. Show a table: page, verdict, what is wrong. The verdict is **Current**, **Behind** or **Unclear** (ask the
   developer). An edit made in Slite is the person's choice: show it, and never suggest removing it unless
   it contradicts the code. Below it, list pages that cannot be read in Slite (deleted, or not shared with the key), map paths
   that no longer exist, and code no page covers.
5. Ask: "Save this list, so you can fix the pages later? Or fix some now?"
   - **Save**: in the map, set `"behind": "<what is wrong>"` on each Behind page and remove it from pages that are
     Current. Say that the list is saved in the repository when this is committed. Do not commit unless asked.
   - **Fix now**: on a new branch, follow `/update-docs` from step 2 for the chosen pages. The change is usually
     "Written by Claude: catch-up of documentation that had fallen behind the code". Remove `"behind"` from each
     page that is fixed.
