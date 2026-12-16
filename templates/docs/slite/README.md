# Slite docs flow: starter kit

Copy everything in the kit folder into the root of your repository (keep the folder structure,
including the hidden `.claude` and `.github` folders), then open Claude Code there and run
`/setup-slite-docs`. See the PDF guide for the full steps. This readme lives in `docs/slite/` so it
never replaces your repository's own `README.md`.

    .claude/commands/update-docs.md        the /update-docs command (daily use)
    .claude/commands/setup-slite-docs.md   the /setup-slite-docs command (guided one-time setup)
    .github/scripts/slite_docs.py          lists channels and pages, pulls, checks and publishes pages
    .github/workflows/slite-docs.yml       on merge: writes the pages to Slite
    .github/workflows/slite-docs-describe.yml   keeps the doc diffs in the PR description
    docs/slite/README.md                   this file
    docs/slite/knowledge-map.json          which page documents which code (filled by setup)
    docs/slite/pages/                      local copies of the Slite pages (filled by setup)

Never commit `.env`. The Slite key goes there locally and in a GitHub secret for the workflow.

New pages: Claude proposes them in the chat; once you confirm, they are written in the pull request
as docs/slite/pages/new-<name>.md, and merging creates them in Slite. GitHub Actions then renames the
file to the real page ID. The only thing created by hand is the channel itself.
