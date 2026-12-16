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

The flow never creates Slite pages. When a new page is needed, a developer creates it empty in
Slite with the title Claude suggests; Claude finds it and fills it in through a reviewed pull request.
