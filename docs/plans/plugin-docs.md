# Plan: plugin documentation in wiki-tools' style

Status: waiting for the owner's approval. Deleted when done (`docs/adr.md`, 11).

**TL;DR**
- Each reader gets a short README (what it is, quick start, use it) and one step-by-step setup guide, `docs/setup.md`. Reference and developer detail move to pages of their own.
- `proton` has no setup guide today; `onenote`'s has one, but its sign-in commands only work from a clone.
- Documentation and one small link test. No script, hook, skill or interface changes, and no decision (`docs/adr.md`) changes.

## What wiki-tools does

Read at `3fafcba`: `README.md`, `docs/setup.md`, `docs/google-setup.md`, `docs/sources.md`, `docs/guard.md`, its decision 28 and "Writing a docs page".

| Its style | Here today |
|---|---|
| The README is short: what it is, what you get, quick start, use it, then a table of pages by reader | `onenote`'s is 3,842 words, `proton`'s 3,405, mixing setup, reference, live-run records and developer notes |
| Setup is numbered steps, each with its command and what you should see | `onenote`: four lists of links into shared sections. `proton`: prose, with no commands for putting the CLI on PATH and no "check it" step |
| One section per client, complete in itself; Windows and Linux told apart in the step | Clients, systems and install routes share paragraphs |
| Pages for users say what to do; how it works inside is on developer pages | `proton`'s README holds about 900 words of recorded CLI output and notes on it |
| A long page starts with a TL;DR; failures are a "You see / Do this" table; what was tested is a table | Partly |

Gaps in the steps themselves:
- **`onenote`, sign-in and status:** the commands name a clone (`~/src/aitchbar-ai-tools/...`), while the documented install is from GitHub. Someone who follows the main route has to work out the path.
- **Both:** no steps for updating the plugin.
- **`onenote`, permissions:** the allow rules start with `*/plugins/onenote/...`. `proton`'s README warns against exactly that, since a lookalike script elsewhere would match. They become absolute paths.

## The pages

| Page | Holds |
|---|---|
| `README.md` | What this is, the plugins, quick start per client, update, a table of pages (using / changing). Layout stays, last |
| `plugins/onenote/README.md` | What it can and can't do, quick start, use it, how your sign-in is protected, what was tested, links |
| `plugins/onenote/docs/setup.md` | The step-by-step guide (below) |
| `plugins/onenote/docs/reference.md` (new) | Commands, walk rows, MCP tools, `ONENOTE_ACCESS_TOKEN`, interface |
| `plugins/onenote/docs/cloud.md` (new) | Cloud environments |
| `plugins/proton/README.md` | As `onenote`'s, with what the hook refuses and Recovery |
| `plugins/proton/docs/setup.md` (new) | The step-by-step guide (below) |
| `plugins/proton/docs/reference.md` (new) | Commands, MCP tools, the hook's known gaps |
| `plugins/proton/docs/recorded-syntax.md` (new) | The CLI's recorded output, for whoever changes `drive.py` |
| `plugins/misc/README.md` | Same headings, still short |

**Names that must keep working.** Scripts, skills, tests and wiki-tools point to sections by name. The READMEs keep `Session header`, `Prerequisites`, `Recovery`, `Recorded syntax` and `Cloud environments`, as a short section with a link where the detail moved. `onenote`'s setup keeps the anchors `#work-or-school-account` and `#3-sign-in`; step 1 of `proton`'s README quick start stays "install the CLI".

## The setup guides

Both: a TL;DR, prerequisites as a table (tool, needed for, Linux, Windows), then numbered steps. Each step has the command for each system and what you should see. Then "If it fails", updating, signing out and removing.

**`onenote`**
1. Install the plugin: Claude Code, then Copilot CLI. Restart, and check that the session header is there.
2. Work or school account only: create the app registration, write `config.json` (Linux, Windows).
3. Sign in, in your own terminal. First get the plugin folder from the session header, then run one line, for bash or PowerShell 7. Or through the agent.
4. Check it: `status`, and what each field should say; then the MCP server.
5. Permissions (recommended).

**`proton`**
1. Install the CLI: download, put it on PATH, `proton-drive version` (Linux, Windows).
2. Sign in, in your own terminal: `proton-drive auth login`.
3. Install the plugin: Claude Code, then Copilot CLI on Windows (Linux isn't claimed yet). Restart.
4. Check it: the session header, `status`, the MCP server.
5. Permissions (recommended), and never allow `proton-drive` itself.

Loading from a clone stays in `CONTRIBUTING.md`; the guides link to it.

## Tasks

1. `proton`: README, setup, reference, recorded syntax.
2. `onenote`: README, setup, reference, cloud.
3. Root README and `misc`.
4. `tests/test_docs.py` (new, about 50 lines): every relative link and `#anchor` in the READMEs, `docs/` and `plugins/*/docs/` resolves. Moving this much text would otherwise break links unseen.

One pull request.

## Done when

- The test suite and `ruff check .` pass, with the existing README tests unchanged.
- Every fact in the old pages is in a new one, or listed in the pull request as dropped.
- No claim about a client or system goes beyond the recorded live runs (`docs/adr.md`, 15).
- **The owner** has followed both guides once, on Windows or Linux: they need real accounts, so an agent can't. Steps not tried are marked so in the guide.

## With the other open plan

`wiki-tools-practices.md` also edits the READMEs (its tasks 6 to 8). This plan goes first, so that those tasks work on the new pages. That plan turned down a checked table of contents, so long pages here start with a TL;DR and no list of contents.

## Not in this plan

A diagram per page, a word limit checked by a test, and rewriting `docs/adr.md`, `docs/live-tests.md` or the skills.
