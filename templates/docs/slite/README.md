# Slite docs in this repository

These files keep the Slite documentation in sync with the code. They come from the slite-docs-flow plugin for
Claude Code: `/setup-slite-docs` added them, `/update-docs` uses them.

    .github/scripts/slite_docs.py               lists, pulls, checks and publishes pages
    .github/workflows/slite-docs.yml            on merge: writes the pages to Slite
    .github/workflows/slite-docs-describe.yml   keeps the doc changes in the pull request description
    docs/slite/knowledge-map.json               which page documents which code
    docs/slite/pages/                           local copies of the Slite pages
    docs/slite/pulled/                          which Slite version each copy came from (do not edit)
    docs/slite/style-guide.md                   how new pages are written (optional)

In the knowledge map, a page can also have `"later": true` (planned, not written yet) and `"behind": "..."`
(what is wrong and still has to be fixed).

**New teammate?** You need:

- access to this repository, and read access to `Synkrato-lokesh/slite-docs-flow` (the plugin);
- the plugin: in this folder run `claude plugin install slite-docs-flow@slite-docs-flow --scope project`,
  then restart Claude Code. Its commands start with `/slite-docs-flow:`, for example
  `/slite-docs-flow:update-docs`;
- Python 3;
- the Slite key in your own `.env` file as `SLITE_API_KEY=...`. Ask for it privately, and never commit `.env`.

New pages: Claude proposes them in the chat; once you confirm, they are written in the pull request as
`docs/slite/pages/new-<name>.md`, and merging creates them in Slite. GitHub Actions then renames the file to the
real page ID. The only thing created by hand is the channel itself.
