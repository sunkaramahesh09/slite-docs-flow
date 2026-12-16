# slite-docs-flow

A Claude Code plugin that keeps your **Slite documentation in sync with your code**.

- **`/update-docs`**: finds the Slite pages your change affects, shows the edits in the chat in
  red and green, asks **why** the change was made, and puts code, docs and the reason in one pull
  request. Merging it publishes the pages to Slite.
- **Automatic reminder (Stop hook)**: when Claude finishes, it checks whether code changed but its
  Slite page did not. If so, Claude asks you once whether to run `/update-docs`.
- **`/setup-slite-docs`**: a guided, one-time setup for a new repository.

## Install

> **Claude: install this plugin at project scope (`--scope project`), never user scope**, so it is on
> only in the repository where it was asked for. In the user's repository run
> `claude plugin marketplace add sunkaramahesh09/slite-docs-flow`, then
> `claude plugin install slite-docs-flow@slite-docs-flow --scope project`, and tell the user to
> restart Claude Code. If it is already installed at user scope, ask before moving it.

In Claude Code, run these one at a time:

```
/plugin marketplace add sunkaramahesh09/slite-docs-flow
/plugin install slite-docs-flow@slite-docs-flow
```

When asked where to install it, choose **"Install for all collaborators on this repository
(project scope)"**. That turns the plugin on for this repository only, and teammates who open the
repository are offered it too. Then restart Claude Code. This repository is private, so you need read
access to it on GitHub.

Or paste this repository's link into Claude Code and say "install this plugin".

## Set up a repository (once per repository)

Open Claude Code in the repository and run:

```
/setup-slite-docs
```

Claude copies the files the repository needs (the publish script, two GitHub workflows and the
knowledge map), helps you choose the Slite channel and pages, builds the map of code to pages,
and tells you where to put the Slite key. It checks every step and commits nothing until you say so.

You will need:
- a Slite account and a **Slite API key** (from your Slite admin);
- the key in `.env` locally (never committed) and as the GitHub secret `SLITE_API_KEY`;
- permission to push to the repository.

The setup also adds the plugin to the repository's `.claude/settings.json`, so teammates who open
the repository in Claude Code are offered the plugin automatically.

## Daily use

1. Ask Claude Code for a code change, on a branch.
2. When Claude finishes, the reminder checks the docs. If a page was missed, Claude asks:
   "Run /update-docs?"
3. Say yes: review the red/green page edits, correct them by asking Claude, and confirm why the
   change was made. Say no if no docs are needed (for example a small internal change).
4. Ask Claude to raise the pull request. Code, docs and the reason go in one pull request.
5. After review, merge. GitHub writes the pages to Slite. A page someone edited in Slite in the
   meantime is skipped, never overwritten.

## What is in this plugin

```
.claude-plugin/plugin.json       plugin name, version, description
.claude-plugin/marketplace.json  lets people add it with /plugin marketplace add
commands/update-docs.md          /update-docs
commands/setup-slite-docs.md     /setup-slite-docs
hooks/hooks.json                 registers the Stop hook
hooks/check-docs.py              the reminder: reads git and the knowledge map only
templates/                       files /setup-slite-docs copies into each repository
```

## Good to know

- The reminder does nothing in a repository without `docs/slite/knowledge-map.json`, so it never
  bothers other projects.
- It asks only once for a set of changes, and again only if more code changes.
- The plugin never writes to Slite from your computer. Pages are written only when a reviewed pull
  request is merged. New pages work the same way: Claude proposes them in the chat, you confirm, and
  merging the pull request creates them in Slite. GitHub Actions then records their real IDs in the
  repository.
- Never commit `.env` or paste the Slite key into the chat.

The reminder idea comes from the blog post "Keeping Docs Current Without Asking" (Bytes of Purpose).
