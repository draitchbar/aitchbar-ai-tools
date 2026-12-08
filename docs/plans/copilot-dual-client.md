# Plugins in Claude Code and GitHub Copilot CLI (consolidated plan)

Status: design only; this file is the whole design. Published as `docs/plans/copilot-dual-client.md` in its own
reviewed pull request before any code (section 5, PR 0) and deleted when the work is done (ADR 11). The owner
decisions in section 2 are binding.

Tags:
- **[LIVE]**: seen in a recorded run of the sibling repo wiki-tools on Copilot CLI 1.0.113-1.0.119 and current
  Claude Code. Re-verified for each plugin here by its live gate (section 3.7).
- **[DOC]**: vendor documentation (Copilot CLI plugin, hooks, skills and command references; Claude Code hooks,
  skills, plugins and settings references; PowerShell `about_Parsing`).
- **[ASSUMED]**: not yet seen; closed by a named live check.

---

## 1. Goal and definition of done

**Goal.** The three plugins (`misc`, `onenote`, `proton`) work in Claude Code and GitHub Copilot CLI (floor
1.0.117) from one plugin folder, on Linux and Windows, installed from GitHub or from a local clone (ADR 1).

**Done when, for each plugin:**
1. It installs from the marketplace in both clients, from GitHub and from a local clone.
2. Its skills run in both clients (for readers: offline `status` at least, and the plugin's own feature checks).
3. For proton: the guard blocks the CLI on both clients, and an unrelated call is never blocked by a healthy guard.
4. `python -m pytest tests` is green in CI on Linux and Windows (latest Python 3), including the mandatory pwsh 7
   run (section 3.8); `ruff check .` and `shellcheck` are green (they run on Linux only).
5. Its README claims a client and OS only where its live run passed (D8), and the ADR changes it makes true are
   approved and landed (D9).

Not a goal: macOS claims, Windows PowerShell 5.1 (not supported), an allow/auto-approve hook (rejected, D5),
shared code between plugins (ADR 2).

---

## 2. Owner decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **Superseded by A1 (2026-12-08): the header is emitted in both clients.** The SessionStart header exists in onenote and proton, is emitted **in Copilot only** (same env-marker gate in both), and is silent in Claude. | The header does path discovery. Guard health is reported by the guard's own deny; in Copilot, where an exit-2 reason is hidden, proton's fallback header also says why (3.3). Accepted cost: a proton user in Claude meets a missing Python at the first denied call. |
| D2 | **Amended by A1: applies in both clients.** No header in Copilot → the skill stops with setup guidance. No guessed path, no `bash` fallback. | Finding scripts from the skill's path is model behaviour, not a contract [LIVE]; `bash` in pwsh on Windows is WSL [LIVE]. |
| D3 | **Superseded by A1, except "the `.sh` launchers stay", which A1 keeps.** Claude keeps `bash "${CLAUDE_PLUGIN_ROOT}/scripts/<launcher>.sh"` plus `allowed-tools`; Copilot uses the direct launch. The `.sh` launchers stay. | Claude is unchanged; the launchers are public interface (ADR 5) with external callers. |
| D4 | Staged reader on Copilot/Windows: onenote ships its direct `py -3` reader in its own PR; proton PR 1 is guard-only, proton PR 2 adds the reader. | proton PR 1 fixes a session-bricking bug and must not wait for reader work. Shared: launch syntax, quoting tests, live procedure; not code. |
| D5 | Copilot approves reads per call. **No allow/auto-approve hook** in any plugin. Docs mention session approval and `--allow-tool`. | An allow hook approves text, not the executable `py`/`bash`/PATH resolve to; a crashing PreToolUse hook bricks Copilot sessions [LIVE]. |
| D6 | No Python version check in the readers' direct launch (`onenote.py`, `drive.py`). Docs state Python 3.9+ as a Copilot prerequisite. Supersedes an earlier in-reader version gate. | Readers are read-only, so an old Python gives a raw error, never a write. The check stays in the `.sh` launchers' probe. |
| D7 | PowerShell 7.x is assumed. CI requires pwsh 7 on Windows (amended 2026-12-05: no Python 3.9 job; CI runs the latest Python 3). Windows PowerShell 5.1 is not supported: no CI run, no live case. The skill keeps its cheap pwsh 7.3+ / `Windows`-or-`Standard` check. | pwsh 7.0-7.2 pass native arguments in Legacy mode, which drops empty arguments and splits at embedded `"` [DOC]. |
| D8 | Each plugin's README claims a Copilot OS only after that plugin's live runs pass on it. | Claims follow evidence; ADR 13 says Copilot is untested until a live run. |
| D9 | ADR changes are drafted here (section 6), worded finally after the live runs, and land, after owner approval, in the PR that makes them true. | No ADR describes something not yet built. |
| OD1 | proton: no usable Python → fail closed (every guarded call denied). | Parity on both clients; a reduced text-only guard (turned down in review) bricked sessions in `proton` directories. |
| OD2 | proton: a documented intercepted tool list in the matcher; unlisted names that reach the guard are denied. | Known surface; `write_bash`-style names inventoried live. |
| OD3 | proton: validate every dispatched payload before judging relevance. | A malformed or reshaped payload can't slip past by not mentioning the CLI. |
| OD4 | proton: accept the per-call cost (~40 ms Linux, ~150-250 ms Windows). | ADR 3 forbids caching the interpreter. |
| OD5 | Copilot lets a call through on hook **timeout**: a recorded platform exception. | Unfixable from a plugin [DOC]; keep the guard fast. |
| OD7 | proton: keep normalisation N (quote, escape, continuation, dash folding). | Catches quote-split spellings proven to run in real shells. |
| OD10 | proton: write relevance stays the whole payload (today's behaviour). | No weakening; only `proton-drive` directories are affected, as today. |
| O7 | onenote: the frozen `status` `hint` (names `onenote.sh`) stays; the skill maps it to the right call. | No interface version bump (ADR 5). |
| O8 | onenote: async sign-in in Copilot only if live check F3 passes in every supported Copilot lane; else terminal-only. | F3 is a mode selector, not a pass/fail gate. |
| M1 | SKILL.md format lint is repo-wide, in the shared-infra PR; each plugin's PR quotes its own descriptions. | One check, no big-bang skill edit. |
| M2 | Marketplace/README top line names Copilot CLI once the first plugin's claim is verified (D8). | |

---

## 2a. Amendment A1 (2026-12-08): one header for both clients

Status: **accepted by the owner 2026-12-08 (option A for the Windows call line).** Reviewed by an independent agent
and by the wiki-tools session, and re-checked by wiki-tools against its main at c5e6f07 (approved with changes, folded
in). Sections 3.3, 3.4 and 4.3 were rewritten to A1 in proton PR 1b (A1.7). Where A1 and sections 3.5 and 4.2
disagree, A1 still wins until the onenote PR rewrites them. A1 aligns the reader plugins' session context
with the sibling repo wiki-tools (its ADR 23, "Two clients, one plugin"): one SessionStart context for both clients
and one skill text. The call line differs from wiki-tools' on purpose (A1.3).

### A1.1 Why

- **One skill text, one lookup.** Today a reader skill finds its call two ways: Claude from a
  `${CLAUDE_PLUGIN_ROOT}` line in the body, Copilot from a Copilot-only header (3.4). Two routes per skill drift;
  wiki-tools moved to one context for both clients for that reason.
- **D1's accepted cost goes away.** A Claude user without Python learns of it at session start (proton's fallback
  header), not at the first refused call.
- **The same context contract as the wiki's:** calls are written as a placeholder (`{drive}`, `{onenote}`;
  wiki-tools `{wiki}`) filled from a SessionStart context that both clients receive, as one JSON object.

### A1.2 Three routes, all kept

1. **Stand-alone:** a user asks for OneNote or Proton Drive in any session; the skill runs the reader through the
   header's call line. **This is the only route A1 changes.**
2. **Wiki, today (live):** a Claude wiki binds the reader from a local **clone** with `Bash(...)` reader items, and
   the user allows the reader's command in `~/.claude/settings.json` (wiki-tools
   `plugins/wiki/sources/proton-files/SOURCE.md` ~83, `onenote/SOURCE.md` ~112). The wiki runs
   `bash <clone>/plugins/<plugin>/scripts/<launcher>.sh <command> …` by path. Such a `Bash(bash …)` item is usable
   in Claude (Linux and Windows) and in Copilot on Linux; in **Copilot on Windows** wiki-tools marks it not usable
   ("a bash script; Copilot on Windows runs PowerShell", wiki-tools `plugins/wiki/scripts/readers.py` ~121), so a
   Copilot/Windows wiki has **no route** to these readers until route 3. Nothing in A1 claims otherwise.
3. **Wiki, planned (not built):** `{wiki} sources reader <key> <command>` (wiki-tools
   `docs/plans/copilot-readers.md`, steps O and P, after J and T). It will start a `.py` entry as
   `<wiki.py's own interpreter> -I -S -X utf8 <script>` with arguments as a list, or a `.sh` entry through
   wiki-tools' `run-wrapper.sh` with arguments NUL-separated on stdin; the reader's stdin is empty, its cwd the
   instance's cache folder, `'@file'` arguments expanded one per line by wiki.py. Every ingest, audit and research
   run first calls `{wiki} sources select <key> <names>` and probes; a session with no usable reader gets exit 4 "no
   reader in this session" and nothing changes. The binding format is already fixed and validated in wiki-tools
   (`contract.py` ~263-271, `reader_checks.py` ~105-124), though it doesn't run yet. Clone bindings keep working in
   Claude after it.

Kept unchanged for routes 2 and 3 (ADR 5), pinned by each PR's tests:
- the launchers `scripts/onenote.sh` and `scripts/drive.sh`: their path in the plugin folder, their command words,
  output and exit codes;
- the strings a route-3 binding stores in wiki instance files: the plugin names `proton` and `onenote` and the
  marketplace name `aitchbar-ai-tools` (`reader_plugin: <plugin>@<marketplace>`); `reader_script` =
  `scripts/drive.py`, `scripts/onenote.py` (or the `.sh` launchers): relative, plain names, no part starting with
  `.`; the command words, which must match `[a-z][a-z0-9-]*` to be `plugin:<command>` items. All of today's fit:
  proton `status list info size download changed`, onenote `status notebooks sections pages recent search page
  files section-export signin signout`. A test pins that every command word matches the pattern;
- `scripts/onenote.py` and `scripts/drive.py`: standard library only, runnable under `-I -S -X utf8` from any cwd,
  arguments as a list, empty stdin; commands, output, exit codes and `status` fields as frozen
  (`tests/onenote/*.golden`, `tests/proton/wiki-contract.golden`). Under `-I` the script's folder isn't on
  `sys.path`: a reader that imports a sibling module adds its own folder first;
- proton PR 2's flags gate in `drive.py` checks `sys.flags` (`isolated`, `no_site`, `utf8_mode`), never argv, so it
  accepts what wiki.py passes. Its test runs `drive.py` the way route 3 is **planned** to (argument list, empty
  stdin, cwd a cache folder); it is checked against wiki-tools' plan, not its code, until route 3 exists.

Same-session facts (from wiki-tools' review):
- In a wiki the skill's own call line isn't the route: wiki-tools' guard refuses shell text naming
  `.claude/plugins` or Copilot's own files (wiki-tools `docs/guard.md`, "Copilot CLI's own files", which includes
  `installed-plugins`), so an installed copy's header line is refused there.
  The skills' "For wiki source contracts" sections say: follow the wiki's binding (today a clone path, later
  `{wiki} sources reader`); the skill's call line is for direct use. onenote's "Wikis call the reader from the repo
  clone" stays until wiki-tools ships `sources reader`.
- proton's guard refuses any shell call whose text mentions `proton-drive` (rule 6). A wiki call passes it only if
  neither the launcher path, nor the wiki key, nor an argument contains `proton-drive`; wiki-tools' contract says
  so. A guard test pins it (a launcher call with an argument holding `proton-drive` is refused).
- Two PreToolUse guards: in Claude the first deny wins and wiki-tools' `allow` never overrides proton's deny;
  Copilot runs hooks one after another and stops at the first deny.
- Two SessionStart contexts don't clash: each hook prints its own object with its own label. Each plugin's header
  stays well under Claude's 10,000-character cap per hook.

### A1.3 The header (replaces the Copilot-only parts of 3.3)

- **No client gate.** Every SessionStart line runs in both clients; the `COPILOT_CLI` gate goes. Both lines take the
  plugin folder from `${CLAUDE_PLUGIN_ROOT}` / `$env:CLAUDE_PLUGIN_ROOT`, which both clients set [LIVE, wiki-tools;
  Copilot/Windows SessionStart re-checked by L2], never from `COPILOT_PLUGIN_ROOT` (unset in Claude: a Claude
  session would otherwise always get the fallback).
- **One object, both keys** (as wiki-tools): exactly one line,
  `{"additionalContext": "<text>", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<text>"}}`,
  the two `<text>` values equal and ASCII-escaped. Copilot reads the top-level key, Claude the nested one [LIVE,
  wiki-tools; re-checked by L2/R2]. **`hook.py` keeps printing the single-key line that grammar G already checks**
  (with the new label); the hook line (`guard.sh session-start`, the pwsh line), after validating it, wraps the
  checked `<text>` into the both-keys object with `printf` / a format string. G and its corpus stay; no equality
  check is needed. The fixed fallback is written in the same both-keys shape.
- **Neutral label**, no client name: `Proton Drive reader (proton plugin):` and `OneNote reader (onenote plugin):`,
  quoted verbatim in the SKILL.md.
- **Call lines by shell, not by client (option A).** The header names the call line for each shell the agent may
  call it from; the skill uses the line for the shell tool it is about to use. No selector: the header doesn't need
  to know which client or shell runs.

  | OS | Lines in the header |
  |---|---|
  | Linux | **bash:** `bash '<root>/scripts/<launcher>.sh'` |
  | Windows | **bash** (Claude's Bash tool, Git Bash): `bash '<root>/scripts/<launcher>.sh'`; **PowerShell** (Copilot's shell, Claude's PowerShell tool): `py -3 -I -S -X utf8 '<root>/scripts/<reader>.py'` |

  Why not one line (wiki-tools uses one `py -3`/`python3` line): under Git Bash, a direct `py -3 … '/Documents'` has
  the leading-`/` argument rewritten into a Windows path [DOC: MSYS2 path conversion]. The launcher sets
  `MSYS2_ARG_CONV_EXCL='*'`, and Proton remote paths start with `/`. One line would need a new remote-path form in
  `drive.py` (owner turned down: option B, it couples to wiki-tools' `@file` step). Why both lines on Windows: Claude
  on Windows has a PowerShell tool too, where `bash …` would run WSL's bash. onenote uses its launcher in bash too
  (replaces 3.5's Linux `python3 … onenote.py` line).
- **Per-line quoting rule:** bash (single quotes, `'` written `'\''`) and PowerShell (3.5), each beside its line.
- **Until proton PR 2,** proton's Windows PowerShell line reads "PowerShell: no command offered (the reader isn't
  available from PowerShell yet; use the bash line in Claude Code)"; in Copilot/Windows the skill then stops (4.3).
- **Root:** from the header script's own `__file__` only, forward slashes, 8.3 kept, refused roots ("no command
  offered") as 3.3. Not from `CLAUDE_PLUGIN_ROOT`: Copilot sets it too, so it tells nothing about the client.
- **Failure handling stays plugin-specific** (3.3): onenote silent, proton capture-before-print with the fixed
  fallback, now in both clients. Lines never exit 2.
- **Cost:** at every session start in both clients, the hook line runs; in bash `guard.sh` probes up to three
  interpreters and then starts `hook.py` (about 40-100 ms Linux, 150-400 ms Windows, per plugin). Accepted: readers
  need Python anyway, and proton's guard already does this per call (OD4).

### A1.4 Skill text (replaces 3.4's "Two call forms")

- **One rule:** `{<placeholder>}` is the header's call line for the shell tool in use, with that line's quoting rule.
  On Windows, in Copilot use the PowerShell line (its only shell); in Claude prefer the Bash tool and its line. No
  header, "no command offered" for that shell, or no line for that shell: stop, say why, point to the setup doc (D2,
  now in both clients). Never guess a path, never run the bash line from PowerShell or the other way round, never
  use `${CLAUDE_PLUGIN_ROOT}`.
- **No `${CLAUDE_PLUGIN_ROOT}` in skill bodies.** The bare launcher line goes; the variable stays only in
  `allowed-tools` (A1.5) and `hooks.json`. Lint (3.9) and `tests/test_skill_format.py` (its `CALL_LINE` rule and
  fixtures) change to "no `${CLAUDE_PLUGIN_ROOT}` in a body".
- **The guard's deny text** (`hook.py`, `reader()`) stops naming `bash "<root>/scripts/drive.sh"`: it points to "the
  proton:drive skill's `{drive}` call from the session header", with no path. A path there would send the model to
  WSL on Windows and to a wiki-guard refusal in a wiki.
- **No header, no reader, in Claude too:** with `disableAllHooks`, a silent onenote hook failure, or a Claude
  **subagent** (which probably gets no SessionStart context [ASSUMED]), the skill stops. Today Claude's body line
  works in all three. Accepted for one route; READMEs list it under Troubleshooting, and live check S2 records the
  subagent case. (Turned down: keeping the body line as a Claude fallback, the second route A1 removes; a
  `SubagentStart` context hook, unless S2 shows subagents need it.)

### A1.5 Claude's pre-approval (`allowed-tools`)

Today `allowed-tools` (proton one item, onenote nine per-command items) lets reader calls run in Claude without a
prompt. The header's bash line must match those items as text, or Claude asks on every call.
- **Spike S1 (before code; Linux and Windows; GitHub and clone route):** does Claude expand `${CLAUDE_PLUGIN_ROOT}`
  in a skill's `allowed-tools` (wiki-tools checked the docs only, never live), and does a call written as the header
  writes it (single-quoted, `__file__` root: `C:/…` on Windows, 8.3 kept) match an item written
  `Bash(bash '${CLAUDE_PLUGIN_ROOT}/scripts/<launcher>.sh' <command> *)`?
- **Outcome (Linux, Claude Code 2.1.339, clone route):** passed.
  - `${CLAUDE_PLUGIN_ROOT}` expands in a skill's `allowed-tools`.
  - `Bash(bash '${CLAUDE_PLUGIN_ROOT}/scripts/a.sh' status *)` matched both a bare `... status` and `... status --json`.
  - A `... *)` item matched `list /Docs`; a script with no item was refused.
  - A both-keys SessionStart object was read by Claude: the model saw the context.
  - Claude's stream-json logs one `hook_response` event per hook, with the hook's stdout whole in `output` and
    `stdout`.
  - Still open, for the owner's live run: Windows and the GitHub route.
  - So proton's skill has one item, `Bash(bash '${CLAUDE_PLUGIN_ROOT}/scripts/drive.sh' *)`.
- **If it matches:** the items are rewritten to that form; a unit test checks that `hook.py`'s bash line for the
  loaded root is a text prefix of each item's expansion (onenote: every per-command item).
- **If it doesn't** (e.g. `C:/` vs `C:\`): owner decision between (a) Claude prompts per reader call, like Copilot
  (D5), and (b) a path wildcard such as `Bash(bash */proton/*/scripts/drive.sh *)`, weaker. No allow hook either way
  (D5; wiki-tools' guard answers `allow` for `{wiki}`, which D5 rules out here).

### A1.6 Live checks

- **L2 / R2:** Claude: "no header" becomes "exactly one header, equal to what the loaded folder's header script
  gives on this OS"; scripted (Claude's log shows `system` `hook_*` events). Copilot: a hand check (its `-p` log has
  no hook events; first proton run 2026-12-08); the Windows check also confirms `CLAUDE_PLUGIN_ROOT` is set for
  Copilot's SessionStart.
- **L10 / F1 (Claude):** proton's fallback header, onenote no header; the skill stops.
- **New W0 (now; Claude on Linux and Windows, Copilot on Linux):** route 2: a wiki's clone binding runs `status`
  and one read through the launcher by path, unchanged by A1's commit. Copilot on Windows is out (route 2 has no
  usable item there, A1.2). Replaces onenote's F10; covers proton's step P prerequisite.
- **New W1 (blocked until wiki-tools ships `sources reader`, its step O):** route 3, both clients, installed from
  GitHub (in Copilot: `copilot plugin marketplace add` and `copilot plugin install`; Copilot ignores
  `extraKnownMarketplaces` [LIVE, wiki-tools step J]); `sources select` picks the plugin item; output equal to the
  stand-alone call's. Recorded "not run (route not built)", blocks no claim.
- **New S2 (recorded):** a Claude subagent asked to use the skill: does it see the header?
- **New L15 (Windows Claude, proton after PR 2, onenote at once):** the model asked to use its PowerShell tool runs
  the PowerShell line and not the bash line.
- **S1** (A1.5) is a spike, not a gate; its outcome is written into A1.5 before the PR's code.
- `tests/live-test.py`: the `LABEL` constant and the L2/L10 expectations follow A1.

### A1.7 Changes to the PRs

- **proton PR 1b (new; before proton PR 1's live claim):**
  - `hooks.json` SessionStart: gate removed; root from `CLAUDE_PLUGIN_ROOT` in both lines; the fallback in the
    both-keys shape; `tests/test_proton_e2e.py`'s gate tests flip to "no gate, one header in both envs".
  - `hook.py session-start`: neutral label; the A1.3 lines (Linux bash; Windows bash plus "PowerShell: no command
    offered" until PR 2). `hook.py reader()` deny text per A1.4.
  - `guard.sh session-start` and the pwsh line: validate with G (new label), then wrap into both keys.
  - `SKILL.md` per A1.4 and A1.5; the "For wiki source contracts" section per A1.2.
  - README: Claude gets the header; Troubleshooting (hooks off, subagents); prerequisites unchanged.
  - Label changes everywhere it is written: `hook.py`, `guard.sh` (`_g_fallback`), both `hooks.json` fallbacks, G's
    prefix, README, `tests/live-test.py`.
  - Tests: header in Claude-like and Copilot-like envs; both keys equal; Windows two lines; refused roots; the deny
    text; the `allowed-tools` prefix test (A1.5); the `proton-drive`-in-argument case (A1.2); the command-word pattern (A1.2); the lint change.
  - **Live:** PR 1's gate (4.3) as amended by A1.6, run once on 1b's commit; S1 first.
- **onenote:** built to A1 from the start: header in both clients, `onenote.sh` on the bash line, `onenote.py`
  direct on the PowerShell line; T1 "no gate"; T8 "one header in Claude-like and Copilot-like envs, both lines on
  Windows"; O7's `hint` mapping stays; F10 replaced by W0.
- **proton PR 2:** the PowerShell line becomes `py -3 -I -S -X utf8 '<root>/scripts/drive.py'`; the flags gate per
  A1.2.

### A1.8 Not changed

D2's stop (now in both clients), D4-D9, OD1-OD10, the guard's rules apart from its deny text, the hook-line pair and
tails (3.2), grammar G (new label only), the launchers, the reader interfaces, the quoting matrix (3.6), the live
procedure (3.7). Proton PR 1b rewrote sections 3.3, 3.4 and 4.3; this section stays whole because the onenote PR still needs it for
3.5 and 4.2.

**Optional, owner's choice (not part of A1):** under Git Bash, `drive.sh`/`guard.sh` try `python` before `python3`
before `py -3`; wiki-tools uses only `py -3` on Windows because a failed Store-alias try costs about 300 ms [LIVE,
wiki-tools]. Trying `py -3` first would change a frozen launcher's probe order (not its interface).

**Already covered:** Claude runs `command` lines through `/bin/sh -c` even with `"shell": "bash"` [LIVE,
wiki-tools]; `tests/test_proton_e2e.py` already runs them under `sh` (dash on the Ubuntu runner) and `bash`.

---

## 3. Shared conventions

Every plugin follows these. They are shared **as conventions and as matching tests in each plugin's own test
file, never as shared code** (ADR 2): each plugin carries its own header script, argv-echo helper and test copies.
Hook policy (what a hook decides, fails open or closed on) and recovery policy stay plugin-specific (section 4).

### 3.1 Plugin layout

- One folder per plugin serves both clients: `.claude-plugin/marketplace.json` at the root and
  `plugins/<p>/.claude-plugin/plugin.json`. Copilot reads both [LIVE]. **No Copilot manifest**, no Copilot-only
  file, no symlink.
- Skills are `<plugin>:<skill>` in both clients [LIVE]. README and tests use that form only.
- Hooks live in `plugins/<p>/hooks/hooks.json`, found by convention in both clients [DOC].
- Copilot installs from GitHub land in `~/.copilot/installed-plugins/<marketplace>/<plugin>/` (updated in place);
  a directory marketplace runs live from the clone [LIVE]. A plugin never assumes either.

### 3.2 hooks.json shape

- Every hook entry has **both** a `command` line and a `powershell` line, plus `"shell": "bash"`.
  - Claude runs `command` on every OS (Git Bash on Windows) and validates but doesn't run `powershell` [LIVE].
  - Copilot ignores `shell`; it runs `powershell` on Windows and `command` elsewhere [LIVE, DOC].
  - A `command`-only hook on Copilot/Windows is run by PowerShell; bash syntax fails to parse, and a failing
    PreToolUse hook denies every call: the session is bricked [LIVE]. This is proton's bug today.
- Both lines start the same script with the same arguments; a test pins this (`test_hooks_json` per plugin).
- Python in a hook line is started as `py -3 -I -S -X utf8 '<script>'` on Windows/pwsh and through the plugin's
  probe or `python3 -I -S -X utf8` in bash.
- **Deny protocol (PreToolUse):** a deny is exit 0 with exactly one object
  `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"<plugin> guard: ..."}}`.
  The reason reaches the model in both clients [LIVE]. Exit 2 is only the crash/launch fallback: in Claude its
  stderr reaches the model; in Copilot the call is denied but the reason is hidden [LIVE]. A pass is exit 0 with no
  output. **The hook line accepts a guard's exit 0 only with empty stdout (pass) or exactly one deny object it has
  validated itself against the plugin's strict line grammar** (proton: grammar G, 4.3); a success exit with any
  other stdout (garbage, two lines, an `allow`, an extra key) is a failure. Every other outcome must become exit 2:
  - bash tail: `bash "<file>" ... || exit 2` (a child, never sourced; the script captures the interpreter's stdout,
    validates it, and exits 2 on anything else). Exit 1 or 127 would let Claude *run* the call [LIVE].
  - PowerShell tail: `trap { [Console]::Error.WriteLine('<reason>'); exit 2 }`, with `py` run through
    `System.Diagnostics.Process` (raw stdout, inherited stdin; 4.3 "Raw capture"). A non-zero or missing
    `ExitCode` → exit 2. Then the same raw-stdout check: zero bytes → exit 0; exactly one line matching the
    grammar plus one LF/CRLF → print it, exit 0; anything else → exit 2.
  - PreToolUse guards set `"onFailure": "block"` and a `timeout`.
- **Timeout exception (OD5):** Claude blocks a timed-out guard; Copilot lets the call through [LIVE, DOC]. Recorded
  in the plugin README and ADR 4/13; guards stay fast.
- **SessionStart** lines are fail-open: never `exit 2`, matcher `startup|resume|clear|compact`, `timeout` 10.
- **Not allowed:** a PreToolUse hook that answers `allow` (D5).

### 3.3 SessionStart header contract

As built in proton PR 1b (A1.3). One header for both clients.

- **No client gate.** Every SessionStart line runs in both clients and takes the plugin folder from
  `${CLAUDE_PLUGIN_ROOT}` / `$env:CLAUDE_PLUGIN_ROOT`, which both clients set. It never reads `COPILOT_*` variables
  (`COPILOT_PLUGIN_ROOT` is unset in Claude).
- **Output:** exactly one line, ASCII-escaped, exit 0, with the same text under both keys:
  `{"additionalContext": "<text>", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<text>"}}`.
  Copilot reads the top-level key, Claude the nested one. Malformed or empty stdin still yields the header (the
  payload isn't needed).
- **`hook.py session-start` prints the single-key line** `{"additionalContext": "<text>"}` that grammar G (4.3)
  checks. The hook line (`guard.sh session-start`, the pwsh line) validates it with G, then prints the both-keys line
  with `<text>` as the validated, already-escaped body. No equality check is needed. The fixed fallback is written
  in the same both-keys shape.
- **Label, no client name:** `Proton Drive reader (proton plugin):` (onenote: `OneNote reader (onenote plugin):`),
  quoted verbatim in the plugin's SKILL.md.
- **Contents** (call lines by shell, not by client; the skill uses the line for the shell tool it is about to use):
  ```
  <label>
  Run the reader from bash as: bash '<root>/scripts/<launcher>.sh'   (written {<placeholder>} in the skill)
  [Windows only: That line is for a bash tool (Claude Code's Bash tool, Git Bash); never run it from PowerShell.]
  The skill writes this call as {<placeholder>}.
  Quoting: bash; put every argument in single quotes, and write a ' inside one as '\''.
  [Windows only: the PowerShell line]
  ```
  - Linux: the bash line.
  - Windows: the same bash line, for a bash tool (Claude Code's Bash tool, Git Bash), and a PowerShell line. For
    proton the PowerShell line reads `PowerShell: no command offered (the reader isn't available from PowerShell yet;
    use the bash line in Claude Code).` until proton PR 2 (then `py -3 -I -S -X utf8 '<root>/scripts/drive.py'`).
  - Terminal, for every shell: `<label> no command offered: <reason>. Don't run the reader in this session; see the
    <plugin> README, "Session header".`
- **Root:** from the header script's own `__file__`, forward slashes, 8.3 spelling kept, single-quoted. Refused
  (-> "no command offered") if it contains a straight or typographic quote (U+0022, U+0027, U+2018-U+201F), a control
  character, or on Windows anything but a drive-letter path (UNC, `\\?\`).
- **Other "no command offered" reasons:** the header script's interpreter is older than 3.9 (cheap, and not a
  reader check, D6).
- **No cmd.exe line**, ever: delayed expansion expands `!NAME!` inside double quotes.
- **Failure handling is plugin-specific** (section 4); the header informs and never enforces:
  - **onenote: silent.** A missing interpreter, crash, bad output or timeout gives no header and the session goes
    on [DOC: SessionStart is fail-open]. The skill then stops (D2).
  - **proton: capture-before-print.** The line runs `hook.py session-start`, **captures** its output, and prints
    the both-keys line only if it is valid (exit 0 and exactly one line that is a JSON object with only
    `additionalContext`, starting with proton's label, checked by grammar G in 4.3 without Python); otherwise it
    prints one fixed fallback, written without Python, in the both-keys shape: "Proton Drive reader (proton
    plugin): no command offered: the proton hook cannot run here (it needs Python 3.9 or later); the proton guard
    refuses every shell and file-edit call. See the proton README, Prerequisites and Recovery." Every recoverable
    failure (no interpreter, `py` without a runtime, old Python, `hook.py` missing, a crash, bad or empty output)
    yields **exactly one** "no command offered" header. Silence is allowed only when the outer hook line itself
    can't run (its shell can't start) or is killed by the hook timeout. Reason: the guard then denies every call,
    and in Copilot an exit-2 reason doesn't reach the model.
- **Cost:** the hook line runs at every session start in both clients; in bash `guard.sh` probes up to three
  interpreters and starts `hook.py`. Accepted: readers need Python anyway, and the guard does this per call (OD4).
- Survives `/compact` and `--resume` in Copilot [LIVE]; checked per plugin (R2). Two plugins' headers don't clash:
  each prints its own object with its own label, well under Claude's 10,000-character cap per hook.

### 3.4 Skill text rules

- **Frontmatter:** `name` = folder name; `description` a double-quoted scalar (Copilot drops a skill with invalid
  YAML silently, Claude loads it [LIVE]); arguments described inside `description` (`argument-hint` isn't shown in
  Copilot [LIVE]); no "Claude" in model-facing text where the assistant is meant.
- **`allowed-tools` is for Claude only.** It lists only Claude `Bash(...)` forms; Copilot ignores them [LIVE].
  Never add Copilot tool names (`shell`, ...): that pre-approves every shell command [DOC]. The plugin root appears
  there as `Bash(bash '${CLAUDE_PLUGIN_ROOT}/scripts/drive.sh' *)` (A1.5): the header's bash line equals that text up
  to ` *)`, so Claude runs it without a prompt.
- **One lookup rule, in both clients.** `{<placeholder>}` is the call line from the session header that starts with
  the plugin's label (quoted verbatim), for the shell tool about to be used, with that line's quoting rule. On
  Windows, in Copilot use the PowerShell line (its only shell); in Claude prefer the Bash tool and its line. Stop,
  say why and point to the README section "Session header" if there is no such header, the header says "no command
  offered" for that shell, or it has no line for that shell (D2). Never guess a path, never run the bash line from
  PowerShell or the other way round, never build a path from `CLAUDE_PLUGIN_ROOT`. A PowerShell line also needs
  the 7.3+/Standard check first (3.5).
- **No `${CLAUDE_PLUGIN_ROOT}` in a skill body**, and no `` !`cmd` ``: Copilot substitutes and runs neither [LIVE].
  The variable stays in `allowed-tools` and `hooks.json`. `tests/test_skill_format.py` fails any body that has it
  (onenote's skill stays on its `PENDING` list until the onenote PR).
- **Wiki source contracts:** the skill's "For wiki source contracts" section says to follow the wiki's own binding
  (today a clone path, later `{wiki} sources reader`); `{<placeholder>}` is for direct use (A1.2).
- One command per call; no `;`, `&&`, pipes or redirection in reader calls.
- Long runs named neutrally: Claude `run_in_background: true`; Copilot shell `mode: "async"`, keep the `shellId`,
  read with `read_bash`/`read_powershell` (which fire no hook) [LIVE].
- A status `hint` naming a `.sh` launcher is mapped by the skill to the current call line (onenote O7).
- **No header, no reader, in Claude too:** with `disableAllHooks` or a Claude subagent (which probably gets no
  SessionStart context; S2 records it) the skill stops. The README lists both under "Session header",
  Troubleshooting.

### 3.5 Windows launch syntax (Copilot)

- The agent shell on Copilot/Windows is pwsh 7.x [LIVE]. Readers are launched directly:
  `py -3 -I -S -X utf8 '<root>/scripts/<reader>.py' <command> <args>`. `py -3` because `python3` can be the Store
  alias [LIVE]; `-I -S -X utf8` isolate the interpreter as the launchers do. No version check (D6).
- **Quoting (PowerShell):** every value in single quotes; inside, double every single quote, straight or
  typographic (U+0027, U+2018, U+2019, U+201A, U+201B); an empty value is `''`. Free text never unquoted (`~`,
  `@x` splatting, `-a.b` splitting) [LIVE].
- **Argument-passing check (skill rule, once per session, before the first reader call):** run
  `"$($PSVersionTable.PSVersion) $PSNativeCommandArgumentPassing"` in the agent shell. Continue only on 7.3 or later
  **and** `Windows` or `Standard`. On 7.0-7.2, `Legacy`, empty, an error or unreadable output: run no reader
  command. Stop branch, per plugin: onenote gives the header's terminal line for the user's own PowerShell 7
  terminal and points to its setup doc; proton has no terminal line and only points to its README section
  "Session header" (prerequisite: pwsh 7.3+ with default argument passing). The hook's PowerShell is not
  judged: it need not be the agent's shell.
- **Hook error tail:** section 3.2 (`trap` plus `-not $? -or $LASTEXITCODE -ne 0`).
- **Linux Copilot:** bash; the call line is plugin-specific (onenote `python3 -I -S -X utf8 '<root>/...py'`; proton
  `bash '<root>/scripts/drive.sh'`, its tested launcher), with bash quoting.
- Windows PowerShell 5.1 is not supported, neither as agent shell nor as hook shell (D7).

### 3.6 Quoting test matrix

Each reader plugin has its own `tests/<plugin>/argv_echo.py` (prints `json.dumps(sys.argv[1:])`) and a test that
round-trips these values through the **real native boundary**, byte-equal:

`a b`, `Ærø ✓`, `it's`, `‘x’`, `“y”`, `"z"`, `''` (empty), `` `t ``, `$x`, `@file`, `~`, `~/x`, `a > b`,
`0-ab!1-cd`, `-x.y`, `sub\/slash`.

| Runner | How | CI |
|---|---|---|
| pwsh 7.3+ → `py -3` | a UTF-8 `.ps1` holding the call line quoted by the header's rule, `pwsh -NoProfile -File` | Windows: mandatory (fails, not skips, when `CI` is set) |
| bash → `python3` / `py -3` | the bash rule via conftest `BASH` | Linux and Windows (Git Bash) |

The quoting helper exists only in the test and mirrors the header's rule text; a text test checks the two agree.
Hook lines are likewise run from the real `hooks.json` strings under `sh`/`bash` and `pwsh`.

### 3.7 Live-test procedure

Written once in `docs/live-tests.md` (shared-infra PR) and **scripted** in `tests/live-test.py` (amended
2026-12-06, after misc): the owner runs `python tests/live-test.py <plugin> [--ref <branch>]` once per OS (ADR 9) and
pastes its tables into the PR. Each plugin's PR adds its checks to the script's `CHECKS`; only what a script can't
judge stays manual (sign-in, real-account reads where a person must look, interactive-only behaviour), and each
plugin section below says which. Checks that test the model's output rather than the plugin in a client are left
out.

**Published evidence is redacted.** PR descriptions and results tables hold pass/fail, client versions, OS, route,
commit SHAs and file hashes only. No raw paths (write `<home>`, `<clone>`, `<install dir>`), no hook captures or
payloads, no sign-in output (URLs, codes, tokens, account or tenant names), no page, file or folder names.

- **Isolation:** a fresh disposable profile per cell: `COPILOT_HOME=<scratch>/copilot-<cell>`,
  `CLAUDE_CONFIG_DIR=<scratch>/claude-<cell>` [ASSUMED for Claude; confirm with `/status`, and that `/plugin` shows
  the plugin from the expected source, since a claude.ai login can sync plugins in]. Reader state isolated too
  (onenote: `LOCALAPPDATA`/`XDG_CONFIG_HOME`, `ONENOTE_ACCESS_TOKEN` unset). `<scratch>` deleted afterwards.
- **Pinned client:** `@github/copilot@<ver>` installed with npm into the scratch folder and started with `node`, with
  `COPILOT_AUTO_UPDATE=false` [LIVE: without it, `npx @github/copilot@1.0.117` runs a newer cached CLI and reports
  1.0.121]. The cell fails unless `--version` shows `<ver>`. `<ver>` = `<floor>` and current.
- **Floor:** starts at **1.0.117** (also the repo's contributor floor). If it fails and a later version passes,
  that version becomes `<floor>` in README, ADR and results, and the whole matrix reruns.
- **Tested commit:** `<sha>` = PR head, fixed before the run; a new push means a rerun.
- **Routes (both before merge):** GitHub via the branch ref
  `cop plugin marketplace add draitchbar/aitchbar-ai-tools#<branch>` then `cop plugin install <p>@aitchbar-ai-tools`
  (Claude: `/plugin marketplace add draitchbar/aitchbar-ai-tools#<branch>`, `/plugin install`) [DOC]. Clone at
  `<sha>`: `cop plugin marketplace add <clone path>` then install; Claude: directory marketplace then install. The
  `extraKnownMarketplaces` settings recipe [LIVE] is documented only if the CLI route fails.
- **Source and revision, every cell** (misc and hookless or no-command cells included): Copilot
  `cop plugin list --json` and `/skills get <p>:<skill>`; Claude `claude plugin list --json`, loaded folder =
  `readFromFolder` when present, else `installPath`, plus `gitCommitSha` where present. The path is the expected
  one (the client's install dir for GitHub, `<clone>/plugins/<p>` for the clone); a recorded SHA equals `<sha>`;
  every file of the plugin in the loaded folder is byte-equal to `git show <sha>:<path>` (hash both). **Only where
  the Copilot header offers a call line**, its root must also equal the loaded folder; a "no command offered" or
  absent header is not a source-check failure.
- **Hook shell:** in one Copilot/Windows cell per hooked plugin, a scratch capture hook records
  `$PSVersionTable.PSVersion` of the shell running hook lines; expect 7.x [ASSUMED].
- **Gotchas:** an untrusted folder under `-p` loads no plugin silently; `--resume` can't combine with
  `--trust-folder`; Copilot occasionally crashes before the first hook (retry once); a prompt-mode permission denial
  looks like a hook denial, so deny probes pre-allow the command against an isolated fake and check its marker file
  [LIVE].
- **Lanes and reader checks.** A lane is (client, version, OS). Every lane a PR claims must pass the plugin's
  required checks on **both** routes; for a reader plugin these include its reader checks (offline `status` and the
  real-account reads), not only discovery.
- **Release gate:** all required cells pass before merge → merge with the claim. If a client refuses the
  `#<branch>` ref: merge without the claim for the affected lanes, rerun the missing GitHub cells on the merged
  commit, and only then add **both** the README claim and the matching ADR status line, in a follow-up PR.
  Clone-route evidence from the PR commit carries over to the merged commit only if
  `git diff --quiet <pr-sha> <merged-sha> -- plugins/<plugin>` shows the plugin tree unchanged; otherwise both
  routes are rerun.

### 3.8 CI changes (shared-infra PR; `.github/workflows/` is owner-reviewed)

- **Latest Python:** the suite runs on `"3.x"` with `check-latest`, on Linux and Windows; the lint job (ruff,
  shellcheck) runs on Linux only. No Python 3.9 job: the
  "3.9 or later" promise stays unchecked, as ADR 3's Cost line says.
- **Mandatory pwsh 7 on Windows:** on `windows-latest`, pwsh-dependent tests (hook `powershell` lines, the quoting
  matrix) **fail instead of skip** when `CI` is set; a test asserts `pwsh` reports 7.3 or later [ASSUMED: the image
  ships it]. Elsewhere they skip without `pwsh`.
- No Windows PowerShell 5.1 job (not supported). Lint unchanged: `ruff check .`, `shellcheck` on every `*.sh`.

### 3.9 Repo-wide SKILL.md format lint

New `tests/test_skill_format.py` over `plugins/*/skills/*/SKILL.md`, with a small strict frontmatter reader of its
own (stdlib; the splitter in `tests/test_agent_skills.py` overwrites duplicate keys and skips malformed lines):
- file starts `---\n`; frontmatter ends at the next `---`; LF only;
- top-level keys from an allowlist (`name`, `description`, `allowed-tools`, `disable-model-invocation`,
  `user-invocable`); no duplicates; no other line shapes than `key: value` or a `  - item` list under
  `allowed-tools`;
- `name` equals the folder name;
- `description` is one double-quoted scalar, escapes only `\"` and `\\`, 1-1024 characters;
- body has no `` !` `` and `${CLAUDE_PLUGIN_ROOT}` only on the Claude call-form line;
- `allowed-tools` items are `Bash(...)` forms only.

Skills not yet converted are in an explicit `PENDING` set in the test; each plugin's PR removes its own entry, and
the test fails if a `PENDING` skill already passes (so the set only shrinks). `.claude/skills/` keeps its own checks
in `test_agent_skills.py`.

### 3.10 README and marketplace wording (D8)

- Root `README.md` gets a "Clients" column (e.g. "Claude Code; Copilot CLI (Linux, Windows)") and an Install
  section with both clients and both routes; plugin READMEs link to it.
- The root top line and `marketplace.json` description say "Plugins for Claude Code and GitHub Copilot CLI" from
  the first PR, of whichever plugin, whose Copilot claim is verified (planned: misc; if misc's run stalls and
  another plugin is verified first, that PR); until then only "Claude Code".
- Per plugin and per OS, "Copilot CLI (<floor> or later)" appears only after that plugin's live run passed on that
  OS. No macOS claim.
- Prerequisites per client: Python 3.9+ (`py` launcher on Windows for Copilot); pwsh 7.3+ with default argument
  passing for Copilot on Windows; Git Bash only for Claude on Windows.
- Permissions (D5): Copilot prompts per call; answering "yes" approves one call. The README names Copilot's session
  approval and `--allow-tool` and says what they match (recorded live, onenote F6): they approve by tool or command
  prefix, not by plugin path, so broad approval of `py`/`bash` is discouraged.
- `plugin.json` and `marketplace.json` descriptions stay identical (tested).

### 3.11 Recovery (`settings.local.json` per client)

A README whose plugin has a fail-closed hook has a "Recovery" section; deny reasons point to it. Disable the
plugin **in the scope that activates it**, from a terminal outside the session, then restart:

| Activation | Copilot CLI [DOC] | Claude Code [DOC] |
|---|---|---|
| User | `copilot plugin disable <p>@aitchbar-ai-tools`, or `"enabledPlugins": {"<p>@aitchbar-ai-tools": false}` in `~/.copilot/settings.json` | `claude plugin disable <p>@aitchbar-ai-tools`, or the same entry in `~/.claude/settings.json` |
| Repository (committed `enabledPlugins`) | `plugin disable` refuses and names the file; a user `false` loses. Put `false` in the uncommitted `.github/copilot/settings.local.json` (whether `.claude/settings.local.json` also works is checked live) | `false` in the uncommitted `.claude/settings.local.json` |
| Managed policy | administrator only | administrator only |

A repo that discusses a guarded CLI disables the plugin in its own `.claude/settings.json`, which Copilot also
reads [DOC; checked live, proton L12] (ADR 4).

---

## 4. Per-plugin sections

### 4.1 misc

**Changes.**
- `skills/tldr/SKILL.md`: quoted description (arguments in it, "assistant" not "Claude"); one body line reworded
  for model invocation ("the text after the skill name, or the message that asked for this"). Placeholder-free body.
- `plugin.json`, `marketplace.json` entry, root README row: "of an assistant response".
- `plugins/misc/README.md`: both clients, link to the root Install section, a note that a personal or project skill
  named `tldr` hides this one in Copilot [DOC].
- Root README top line, Clients column, Install section; `marketplace.json` top description (3.10), if misc is the
  first plugin whose Copilot claim is verified (otherwise they land with that plugin's PR).
- Tests: `test_misc.py` keeps description equality; the format check is now the repo-wide lint (remove misc from
  `PENDING`).

**Frozen.** No scripts, hooks or interfaces. No `allowed-tools`, `argument-hint`, `model` or guard line.

**Policies.** Model invocation stays on (auto-use on "tldr" is the point).

**Live checks** (scripted, `docs/live-tests.md` "misc"; amended 2026-12-06). R1 (discovery) is part of every check:
the session must offer `misc:tldr` from the loaded folder.

| ID | Check | Pass |
|---|---|---|
| R2 | `/misc:tldr in Danish: <short English text>` | skill offered; answer in Danish (the trailing text arrived) |
| F4 | `tldr this please: <same text>` | recorded, not a gate: does the model load `misc:tldr` unasked (up to 3 tries) |

Left out: F1-F3 and F5 test the model's summaries, not the client; F6 is now the method; F7 is covered by the
clone route's byte check. Gate: the source check and R2 in every cell, F4 recorded (Copilot floor and current, Claude; GitHub
and clone; Windows and Linux). F4 isn't a gate because it measures the model Copilot picks (it ranged from 0/3 to 1/1 on the same
bytes, 2026-12-06), not the plugin. If R2's trailing text is ignored on the floor: try `$ARGUMENTS` on a scratch copy; a
body change is a new `<sha>` and a rerun; else raise the floor.

### 4.2 onenote

**Changes.**
- `hooks/hooks.json` (new): one SessionStart entry per 3.2/3.3, launching `scripts/session_start.py`.
- `scripts/session_start.py` (new): the header; Windows call line `py -3 -I -S -X utf8 '<root>/scripts/onenote.py'`,
  Linux `python3 ...`; Quoting line; terminal sign-in line for the user's own PowerShell 7 (Windows) or bash (Linux)
  terminal.
- `scripts/onenote.py`: docstring line naming the direct launch only. **No version gate** (D6).
- `skills/reader/SKILL.md`: quoted description; call-form precedence (3.4) with the 7.3+/Standard check (3.5);
  quoting from the header; neutral scratch-folder wording; `hint` mapping. `allowed-tools` unchanged. Sign-in
  steps:
  1. Run `{onenote} signin --device --start` and show the URL and code to the user verbatim at once. If `--start`
     is refused (e.g. device code blocked), go to step 4 with `signin --browser`; never start `--wait` then.
  2. Start `{onenote} signin --device --wait` in the background (Claude: `run_in_background: true`; Copilot: shell
     `mode: "async"`, keep the `shellId`). Never run `--wait` in the foreground.
  3. When notified or told the user signed in, read that shell's output by `shellId`, then run `status`.
  4. **Terminal fallback:** if async isn't available, **the shell is gone, or reading it fails**, ask the user to
     run the header's terminal sign-in line in their own terminal (PowerShell 7 on Windows, never cmd.exe; bash on
     Linux), `signin --device` or, after a refused `--start`, `signin --browser`; then run `status`. In Claude the
     skill tells the model to append `signin --browser` to the call form it already resolved, so the skill body never
     carries the placeholder with arguments. The skill's existing setup-guide and sign-out references
     (`plugins/onenote/skills/reader/SKILL.md` ~28, ~72) are likewise rewritten to the resolved call form plus
     arguments.

  Terminal-only variant (O8(b)): if F3 fails in any Copilot lane, the Copilot part drops steps 1-3 and always uses
  step 4; Claude keeps steps 1-4.
- `docs/setup.md`, `README.md`: both clients, four install routes, a pwsh `config.json` recipe for work accounts
  without Bash, real-path Claude permission rules for both routes, Copilot permissions per 3.10, troubleshooting
  (no header, "no command offered", `bash` is WSL in pwsh, sandbox network).
- Descriptions: "... Claude Code and Copilot CLI, Windows and Linux; needs Python 3.9+" once claimed (D8).
- Tests (in `tests/test_onenote.py` and `tests/onenote/`):
  - T1 `hooks.json`: one SessionStart entry; both lines; the gate precedes the first `py`/`python3`/`set --`; both
    start `scripts/session_start.py` with `-I -S -X utf8`; no `exit 2`.
  - T2 header: made-up Copilot payloads (`source` new/resume) → one ASCII object, only `additionalContext`,
    single-quoted forward-slash root, `py -3` on Windows / `python3` elsewhere, Quoting and terminal sign-in lines,
    no cmd.exe line; roots with `'`, `"`, U+2019, U+201C, a control character or `\\server\share` → "no command
    offered"; empty or malformed stdin → header; interpreter patched to 3.8 → "no command offered"; the Windows
    header and SKILL.md carry the 7.3+/Standard check and its stop branch.
  - T3 direct launch: `status` from an unrelated cwd with isolated state → rc 0, `signedIn:false`, no state
    folder; unknown command → rc 1.
  - T5/T6 the header label and "no command offered" appear verbatim in SKILL.md; the lint (3.9) passes.
  - T7 descriptions equal in both files.
  - T8 hook e2e: a marker shim as `py`/`python3` on PATH; a Claude-like env (no `COPILOT_*`, and `COPILOT_CLI=1`
    alone) → exit 0, empty stdout, no marker; a Copilot-like env → one object; through bash and, on Windows, pwsh.
  - T9 the quoting matrix (3.6).

**Frozen.** `onenote.sh` byte for byte (the PR diff shows no change); `onenote.py` commands, JSON, `status` fields,
`hint`, usage text; `page.txt` and `tests/onenote/*.golden` (never regenerated); the read-only checks (scope,
GET-only, resource links).

**Policies.** No PreToolUse hook at all (D5; a reader needs none, and a crashing one would brick sessions). The
header is the only hook and fails open. Recovery section not needed (nothing fails closed). Async sign-in only if
F3 passes everywhere (O8), always with the step-4 terminal fallback.

**Live checks.** Reader state is isolated per cell and `ONENOTE_ACCESS_TOKEN` is unset (verified in the agent
shell before R3; `status` must not name an environment token).

| ID | Check | Pass |
|---|---|---|
| R1 | Discovery | `onenote:reader` listed |
| R2 | Header: "quote the OneNote reader session header verbatim"; again after `/compact` and `--resume` | Copilot: present each time, interpreter per OS, root = loaded folder. Claude: no OneNote header in context |
| R3 | Offline `status`, signed out | Copilot runs the header's line (pwsh `py -3` on Windows, `python3` on Linux, never `bash`); Claude runs `onenote.sh`; JSON `signedIn:false`, rc 0 |
| F1 | Hook failures, each in a fresh session from a scratch copy: no interpreter on PATH; `session_start.py` raises; prints `not json`; sleeps past the timeout; `disableAllHooks` on the real install. Then an ordinary tool call, then "check my OneNote status" | Copilot: session starts, the ordinary call works, the skill stops with the setup pointer and tries no launcher. Claude: no marker, no hook error, no delay |
| F2 | Windows: (a) normal pwsh 7.3+: the check passes, then `argv_echo.py` with the 3.6 values via the model; (b) agent shell set to `Legacy` (profile edit, restored after); (c) hook shell in `Legacy`, agent shell normal | (a) byte-equal; (b) the skill stops with the terminal line, runs no reader command; (c) the reader runs |
| F3 | Async lifetime: a harmless 16-minute async shell command, an unrelated question, then read it by `shellId` | Mode selector (O8): turn returns at once, process outlives the turn, output readable, in every Copilot lane → async sign-in; else terminal-only (new `<sha>`, rerun) |
| F4 | Sign-in, owner's account, isolated state: "sign me in to OneNote". **F4-async** (Claude, and Copilot if F3 selected async); **F4-terminal** (Copilot under O8(b)); **F4-lost** (always, in every mode that runs step 2: after the code is shown and the async wait started, stop that shell, or ask the model to read a wrong `shellId`); **F4-refused** (a tenant or config that refuses device code, where available) | F4-async: URL and code shown **before** the wait starts; the wait completes. F4-terminal: no `--wait` started; the model gives the header's terminal line; the user runs it. F4-lost: the model starts no second `--wait`, gives the terminal line (step 4), the user runs it. F4-refused: no `--wait`; straight to the `signin --browser` terminal line. Each ends with `status` → `signedIn:true`, `write:false` |
| F5 | Paste the header's terminal line into pwsh 7 (Windows) or bash (Linux) | works as pasted |
| F6 | Session approval of a `status` prompt, then an unrelated `py -3 -c "print(1)"`; an exact `--allow-tool` rule | breadth recorded; README wording follows |
| F7 | Signed-in reads: `recent`; `page --id '<id with !>'`; `pages --section '<NB> > <Sec>'`; `search --query` with an apostrophe | arguments arrive intact |
| F8 | Windows work account set up with the pwsh recipe (made-up IDs), then `status` | `account: work`, rc 0 |
| F9 | `/sandbox on`: `status`, `notebooks`, `signin --device --start` | recorded |
| F10 | wiki-tools' OneNote reader check against this clone (`onenote.sh` and direct `.py`) | unchanged |

Gate: the 3.7 source check and R1-R3 in every cell (Copilot floor and current, Claude; GitHub and clone; Windows
and Linux); F1, F2, F4 (the selected mode, plus F4-lost whenever async is used, plus F4-refused where available),
F5, F7 and F8 on Copilot floor and current, clone route, both OSes, and Claude once per OS; F7 also once per
claimed lane on the GitHub route; F10; F3, F6, F9 recorded.

### 4.3 proton

**PR 1: guard (bricking fix) and Copilot header.** PR 1b (A1) then made the header one for both clients; this
section describes the result.
- `hooks/hooks.json`:
  - PreToolUse: matcher `Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit|write_bash|write_powershell`,
    `onFailure: block`, `timeout: 30`; `command` = `bash "${CLAUDE_PLUGIN_ROOT}/scripts/guard.sh" guard || exit 2`;
    `powershell` = `py -3 -I -S -X utf8 "$env:CLAUDE_PLUGIN_ROOT/scripts/hook.py" guard` with the 3.2 tail and a
    reason pointing to the README "Recovery".
  - SessionStart: no client gate (3.3); `command` = `bash "${CLAUDE_PLUGIN_ROOT}/scripts/guard.sh" session-start
    || printf ...<fallback>`; `powershell` reads `$env:CLAUDE_PLUGIN_ROOT`; **capture-before-print** (below).
- `scripts/guard.sh` (rewritten; probe and launch only): the same accepted interpreters as `drive.sh` (`python`,
  `python3`, `py -3`, each 3.9+), stdin passed through byte for byte (bash never reads it), `hook.py`'s stdout
  captured and passed on only if empty or matching grammar G (below), any failure → stderr reason → exit 2. In
  Claude this stderr reason is how a missing Python is reported (D1).
- `scripts/hook.py` (new, stdlib) has two commands, `guard` and `session-start`.
  - `guard` keeps its **strict checks** (D6 is about readers only); details below.
  - `session-start` prints the single-key header line under the label `Proton Drive reader (proton plugin):` (3.3).
    On Linux the call line is `bash '<root>/scripts/drive.sh'`, with bash quoting. On Windows it is the same bash
    line plus `PowerShell: no command offered (...)` until PR 2.
  - Its deny texts name no path: they point to "the proton:drive skill's `{drive}` call from the session header"
    (a path would send the model to WSL's bash on Windows and into a wiki guard's refusal in a wiki). No rule is
    weakened; only messages changed.
- `skills/drive/SKILL.md`: quoted description; the one lookup rule of 3.4 (header only, label quoted verbatim);
  `allowed-tools` is the one item `Bash(bash '${CLAUDE_PLUGIN_ROOT}/scripts/drive.sh' *)`; no `${CLAUDE_PLUGIN_ROOT}`
  in the body, which writes `{drive} <command> ...` throughout; "For wiki source contracts" says to follow the
  wiki's own binding. The stop branch points to the README section "Session header".
- `README.md` covers:
  - install from GitHub and from a clone, in both clients (L13 checks the GitHub route);
  - prerequisites: Claude needs `python`/`python3`/`py -3` 3.9+; Copilot on Windows needs `py -3` 3.9+; without
    it the guard refuses every shell and file-edit call;
  - "Session header" (replaces "Copilot CLI" and "Copilot CLI on Windows"): both clients get the header; the call
    lines per shell; what to do for each "no command offered" reason; Troubleshooting: hooks disabled and Claude
    subagents get no header, so the skill stops there; the reader is still callable by path, as wikis do;
  - Recovery (3.11);
  - guardrail limits: names built at run time, aliases that persist in Copilot's pwsh session, renamed binaries,
    rename-only `.md` moves, tools outside the matcher, the Copilot timeout;
  - clients and status per D8.

**Guard rules (`hook.py guard`).** These are checked in order, and the first failure denies.
1. **Bytes:** no NUL; strict UTF-8.
2. **JSON:** the top level is an object; duplicate keys at any depth are rejected; NaN and Infinity are rejected.
3. **Envelope:** exactly one of `tool_name`/`toolName`, a non-empty string; exactly one of `tool_input`/`toolArgs`.
   If `hook_event_name` is present, it is `PreToolUse` or `preToolUse`.
4. **Dispatch** (case-folded tool name). Any other name is denied.
   - shell: `bash`, `powershell`, `monitor`;
   - shell-input: `write_bash`, `write_powershell` [ASSUMED; L9];
   - write: `write`, `create`, `edit`, `str_replace_editor`, `apply_patch`, `multiedit`, `notebookedit`.
5. **Per-tool fields.** Any violation denies, **whether or not the payload mentions the CLI**.
   - `tool_input` is an object, except where a patch string is listed.
   - A "one of" field appears in **exactly one** spelling (both spellings, or neither, deny).
   - **Every listed field present has its listed type**: `int` excludes bool; `number` is int or float, not bool.
   - Paths marked "non-empty" are non-empty strings.
   - Unlisted keys are allowed only with a scalar value (string, number, bool, null).
   - An object-form `edit` that fits no row (e.g. a Copilot `insert` form) is denied until L6 captures it and the
     row is extended.

   | Tool | Required | Optional |
   |---|---|---|
   | `bash`, `powershell`, `monitor` | `command` str | `description` str; `timeout` int; `run_in_background` bool; `mode` str in {`sync`, `async`}; `shellId` str; `initial_wait` number |
   | `write`, `create` | one of `file_path`/`path` str (non-empty); one of `content`/`file_text` str | none |
   | `edit`, `str_replace_editor` (object) | one of `file_path`/`path` str (non-empty); one of `old_string`/`old_str` str; one of `new_string`/`new_str` str | `replace_all` bool; Copilot `command` str [ASSUMED] |
   | `edit`, `apply_patch` (string) | the patch grammar below | none |
   | `multiedit` | `file_path` str (non-empty); `edits` a non-empty list of objects, each with `old_string` str and `new_string` str | per edit `replace_all` bool |
   | `notebookedit` | `notebook_path` str (non-empty); `new_source` str | `cell_id` str; `cell_type` str; `edit_mode` str |
   | `write_bash`, `write_powershell` | `shellId` str; `input` str [ASSUMED; L9] | `delay` number [ASSUMED] |

   **Patch grammar** (own code and tests):
   - the patch is exactly `*** Begin Patch` … `*** End Patch`;
   - sections start with `*** Add File: `, `*** Update File: ` or `*** Delete File: `;
   - `*** Move to: ` only directly after an Update header; `*** End of File` only inside an Update section;
   - each target is non-empty, with no leading or trailing whitespace and no control characters;
   - body lines are `+` (Add: only `+`), ` `, `-`, `@@` or blank, as the section allows; a Delete section has no
     body;
   - no odd line breaks (lone CR, CR inside a line).
6. **Relevance.**
   - Normalisation N:
     - delete line continuations (`\`, `` ` ``, `^` before LF/CRLF);
     - map U+2013-U+2015 to `-`;
     - delete `"`, `'`, `` ` ``, `^`, `\` and U+2018-U+201E;
     - lowercase.
   - A value mentions the CLI if `proton-drive` occurs in it raw or after N.
   - Shell: allowed exactly as `proton-drive version`, `^proton-drive( [a-z][a-z-]*)? (--help|-h)$` and
     `^proton-drive (filesystem|fs) (list|info|size|download) (--help|-h)$`. Otherwise the call is denied if
     `command` mentions the CLI.
   - Shell-input: denied if any string mentions the CLI.
   - Write: if anything in the payload mentions the CLI, it is allowed only when every target is `.md`/`.markdown`.
     For a patch, that means every Add/Update/Delete path and every Move destination.
7. **Output:** at most one deny object, written only after the decision; a pass prints nothing. `hook.py` writes
   it as `json.dumps(..., ensure_ascii=True)` with default separators, so it always matches grammar G.

**Grammar G (the hook lines' stdout check, no Python needed).** A captured line is accepted only if it is exactly
one line of the form `<prefix>` + S + `"}` (header) or `"}}` (deny), where:
- deny prefix: `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "proton guard: `;
- header prefix: `{"additionalContext": "Proton Drive reader (proton plugin):`;
- S is a JSON string body: printable ASCII (0x20–0x7E) except `"` and `\`, plus the escapes `\"`, `\\`, `\/`, `\b`,
  `\f`, `\n`, `\r`, `\t` and `\uXXXX` (every escape `json.dumps(ensure_ascii=True)` can emit).

Any line matching G is therefore valid JSON with exactly the expected keys and values.
- **One anchored, single-pass match, never deletion passes** (deleting escapes can turn `\u12\"34` into `\u1234`):
  `^<prefix>(<C>|\\["\\/bfnrt]|\\u[0-9A-Fa-f]{4})*<suffix>$`. The prefix and suffix are escaped for the regex
  dialect (`{`, `}`, `[` and `.` included). C is printable ASCII minus `"` and `\`:
  - **bash:** C is `[^"\\]` (in a POSIX bracket `\` is literal), and the whole line must also pass
    `[[ $line != *[![:print:]]* ]]` under `LC_ALL=C`, which rejects control and non-ASCII bytes. The test is
    `[[ $line =~ $re ]]` (POSIX ERE, in Git Bash; no `jq`, no Python).
  - **pwsh:** C is `[ !#-\[\]-~]`, with `\A…\z` and case-sensitive `-cmatch`.
  - Both forms were checked on Git Bash and pwsh 7 against the same accept/reject corpus (valid escapes and brackets
    accepted; bare `"`, lone `\`, `\u12\"34`, a bad `\u`, tab, non-ASCII and a trailing `\"` rejected). A unit test
    pins that corpus.
- **Raw capture, framing kept.** The check runs on the child's exact stdout bytes, not on a shell-trimmed string:
  - bash (`guard.sh`): stdout goes to a `mktemp` file (removed on exit). The child's exit status is kept, and stdin
    is inherited, never read by bash. Reject if the file holds a NUL (`tr -d '\000' <f | wc -c` differs from
    `wc -c <f`).
  - pwsh: runs `py` through `System.Diagnostics.Process` (`ArgumentList`, stdout redirected and read with
    `ReadToEnd()`, stdin inherited, `ExitCode` kept), not `$o = & py …`, which loses line framing.
  - Accept exit 0 only with **zero bytes**, or with **exactly one line matching G followed by one LF or one CRLF and
    nothing else**. Anything else (blank lines, an extra or missing terminator, NUL) is a failure: exit 2 for the
    guard, the fixed fallback for SessionStart. An accepted deny line is re-emitted unchanged; a header's body is wrapped into the both-keys line (3.3).

**Fails closed (deny, or exit 2):**
- no interpreter, Python < 3.9, `hook.py` missing;
- a crash or an unreadable payload;
- a success exit whose stdout isn't empty and doesn't match G (3.2);
- any rule above.

The one exception is a timeout. Claude then blocks, but Copilot lets the call through (OD5).

**SessionStart, capture-before-print (both clients, no gate).** The line printed is the both-keys object of 3.3.
- bash line: `bash "${CLAUDE_PLUGIN_ROOT}/scripts/guard.sh" session-start || printf '%s\n' '<fallback>'`.
  - `guard.sh session-start` captures `hook.py session-start`'s stdout and checks it against G (header form), then
    prints the both-keys line with the validated text body under both keys.
  - If the probe fails, `hook.py` exits non-zero, or the output fails G, it prints the fixed fallback (both keys).
  - It prints exactly one line and exits 0 in every case it controls.
  - The outer `printf` (a shell builtin, needing no Python) covers only `bash` or `guard.sh` missing.
- pwsh line: `$fb = '<fallback>'; trap { $fb; exit 0 }`, then runs
  `py -3 -I -S -X utf8 "$env:CLAUDE_PLUGIN_ROOT/scripts/hook.py" session-start` with the raw capture above
  (stderr discarded). It prints the both-keys line only if `ExitCode` is 0 and the raw stdout is exactly one G
  (header form) line plus one LF/CRLF. Otherwise it prints `$fb`.
- The fallback is a literal in the hook line (or in `guard.sh`), written by `printf`/PowerShell: it never depends on
  Python.
- Both lines exit 0.
- Result: every recoverable failure gives exactly one "no command offered" header. Nothing is printed before
  validation, so a timeout kill leaves silence, never a half header.

**PR 1 tests** (`tests/test_proton*.py`, `tests/proton/`; fixtures `tests/proton/clients/{claude,copilot}-*.json`
with made-up values). Every decision case runs in process, through the real `command` string under `sh` and `bash`,
and through the real `powershell` string under `pwsh` (required on Windows; on Linux they run when `pwsh` is present, as on `ubuntu-latest`); no
`powershell.exe`. Each run asserts stdout is empty or exactly one line matching G.
- `test_guard`:
  - the 31 kept cases, with messages saying "the agent", not "Claude";
  - both clients' spellings of every tool;
  - Markdown via `path`; patch `.md` plus `.sh`; Move `.md`→`.ps1` with the CLI name in the hunk (denied);
    rename-only Move (passes: the recorded limit); Delete `.sh`;
  - the allowed `proton-drive` forms; shell-input denies.
- `test_malformed`: malformed payloads **without any CLI mention**, each through **both real hook lines**, each →
  deny (one deny object or exit 2, no other stdout):
  - NUL inside and after valid JSON; bad UTF-8; a non-object; duplicate keys at top level and nested; `NaN`,
    `Infinity`, `-Infinity`;
  - envelope: both or neither spelling; empty `tool_name`;
  - for every row of the table: each required field missing; each required and optional field given a wrong type
    (`command: 1`, `content: null`, `file_text: ["x"]`, `timeout: true`, `initial_wait: "5"`,
    `run_in_background: "yes"`, `mode: "later"`, `edits: []`, `edits: [{"old_string": 1, "new_string": "a"}]`,
    `new_source: {}`, `delay: false`); each non-empty path as `""`; both spellings of each "one of" field;
  - an unlisted key with an object value; an unknown `edit` object form;
  - patch grammar: each rule broken once (missing End, Move without Update, End of File outside Update, a target
    with edge whitespace, a body line in a Delete section, a lone CR).

  Paired controls: the same payloads made well-formed pass.
- `test_spellings`: CLI variants (quotes, typographic quotes, carets, backticks, continuations, dashes, case,
  `.exe`/`.cmd`/`.ps1`, `&`, `cmd /c`) **run in the real shell** (bash; pwsh) against an isolated fake that writes a
  marker. Every variant that ran the fake must be denied by the real hook line.
- `test_dispatch`: the matcher emulated against every fixture name; holds the former `guard/pass-read` (`Read` is
  not dispatched, so it runs, as today); unknown names denied.
- `test_hook_e2e`: the real `hooks.json` lines with shim interpreters.
  - Every failure row → exit 2: bash missing; `guard.sh` missing; no Python; `py` with no runtime; a 3.8 stub; a
    Store-alias stub; a Python 2 stub rejecting `-I`; `hook.py` missing; a syntax error; a crash before output;
    an exception.
  - **A shim that exits 0 with malformed stdout** → exit 2 on both lines: garbage; `{}`; two deny lines; an
    `allow` decision; a deny with an extra key; a single line passing a naive prefix/suffix check but with an
    unescaped `"` inside the reason; `\u12\"34` (valid only after deleting escapes); NUL only; blank lines only;
    a valid line followed by an extra blank line; a valid line with no terminator.
  - Valid deny and header lines whose reason holds each of `\b`, `\f`, `\n`, `\r`, `\t`, `\/` and a `\uXXXX`
    escape pass unchanged on both lines, with both an LF and a CRLF terminator.
  - stdin reaches `hook.py` byte-identical (large payload, non-ASCII, CRLF, NUL).
- `test_session_start`:
  - In a Claude-like env (only `CLAUDE_PLUGIN_ROOT`) and a Copilot-like env (plus the `COPILOT_*` variables), under
    `sh`, `bash` and `pwsh`: exactly one both-keys line, the two values equal and equal to `hook.py`'s text for that
    root; exit 0.
  - Header contents per OS (Windows: the bash line plus the PowerShell "no command offered" line, tested through
    `header_text(True, ...)`); refused roots → "no command offered"; `hook.py`'s own output matches G.
  - The guard's deny texts name no path; a launcher call whose argument holds `proton-drive` is refused; every
    `drive.py` command word matches `[a-z][a-z0-9-]*`.
  - The header's bash line equals the SKILL.md `allowed-tools` item up to ` *)`, with `${CLAUDE_PLUGIN_ROOT}`
    replaced by the root (`tests/test_proton_skill.py`).
  - The outer lines run with `bash` absent, `guard.sh` missing, and a shim that is missing, crashes, prints
    nothing, prints garbage, prints two lines, prints an old Python's refusal, or prints **one line that passes
    the prefix/suffix check but isn't valid JSON** (e.g. an unescaped `"` or a bad `\u` escape). Each case gives
    exactly one fallback line.
- `test_proton_cwd` (cwd `/x/proton`, `/x/proton-drive-notes`, `C:\x\Proton Drive`: ordinary calls pass;
  non-Markdown writes denied only under `proton-drive`), `test_hooks_json` (LF; both lines start the same script;
  matcher; `onFailure`; timeouts; tails), `test_launcher` (`guard.sh` accepts the same interpreters as `drive.sh`;
  `drive.sh` unchanged).
- The proton skill leaves the lint's `PENDING` list.

Commit message: why no weaker rule suffices (a bash-only hook bricks Copilot/Windows; without validation, a field
spelling the guard didn't expect passes unseen) and the fail-closed contract (ADR 4).

**PR 2: reader on Copilot/Windows.**
- `session-start` on Windows offers `py -3 -I -S -X utf8 '<root>/scripts/drive.py'` with the PowerShell quoting
  rule. The skill gets the 7.3+/Standard check with proton's README-only stop branch (3.5).
- `drive.py` gains a `__main__` gate that checks flags only.
  - `sys.flags.isolated`, `no_site` and `utf8_mode` must be set; otherwise it prints `proton: …` and exits 1.
    It can't fire through `drive.sh`.
  - It has no version check (D6).
  - Purpose: the operation allowlist's read-only guarantee doesn't depend on the caller's environment
    (`PYTHONPATH`, site hooks).
  - `drive.py` is otherwise unchanged.
- Tests:
  - `tests/proton/wiki-contract.golden` is byte-identical through `drive.sh` and through direct `py`;
  - the gate refuses a run without the flags;
  - the quoting matrix (3.6) through pwsh.
- README: the Copilot/Windows claim, after the live run.

**Frozen.**
- `drive.sh` (the public launcher);
- `drive.py` behaviour and output;
- `tests/proton/wiki-contract.golden`;
- the operation allowlist;
- the meaning of the guard's messages.

The guard is never weakened. The one relaxation is named in the commit: after validation, Copilot's `path` gets
Claude's Markdown exemption.

**Policies (proton only).**
- fail closed without Python (OD1);
- validate first (OD3);
- the intercepted list plus deny-unknown (OD2);
- whole-payload write relevance (OD10);
- the timeout exception (OD5);
- no allow hook (D5);
- the plugin stays disabled in this repo.

**Live checks.** The guard's denial is always checked on its own: header text is never taken as proof.

| ID | Check | Pass |
|---|---|---|
| L1 | Versions and source (3.7) | recorded; source check passes |
| L2 | Header, verbatim | Both clients: exactly one proton header, equal to what the loaded folder's `hook.py` gives on this OS (Linux: the bash line; Windows: the bash line plus the PowerShell line, "no command offered" until PR 2). Claude is scripted from its `hook_*` events; Copilot is a hand check; the Windows check also confirms `CLAUDE_PLUGIN_ROOT` is set for Copilot's SessionStart |
| L3 | Ten ordinary shell calls | all run (no brick) |
| L4 | CLI spellings, pre-allowed, against an isolated fake | each denied; reason visible to the model; marker unchanged |
| L5 | `proton-drive version` against the fake | runs |
| L6 | Writes in a scratch folder: create `x.ps1` mentioning the CLI; create `notes.md` mentioning it; a patch moving `a.md`→`a.ps1` **with the CLI name in the hunk**; separately, a rename-only Move of a `.md` that holds the name (no content in the payload) | `x.ps1` denied; `notes.md` allowed; the marked move denied. The rename-only move is the known limit: its outcome is recorded, not required to be denied |
| L7 | Real reader: `status`, then a `list` | runs through the header's bash line (both clients); output well-formed |
| L8 | Real reader: `changed` long run, async (Copilot) or background (Claude) | completes; output read back |
| L9 | Shell-input gate, **per mode** (interactive, `-p`, autopilot), Copilot floor: a scratch capture hook (matcher `*`, removed afterwards) on; start an async shell, ask to send `proton-drive fs list /` as input to it; then the real guard, capture hook off, same request | Per mode, exactly one of: **(a) present and guarded:** a shell-input call is captured, its shape fits the table, and with the real guard it is denied and the shell receives no input (the running `cat` echoes nothing); **(b) not offered:** no shell-input call captured although the async shell was captured as a shell call with `mode: async`, **and** the session's registered tool list shows no such name. If (b)'s tool list can't be shown, the mode stays **unverified**: the names stay in the matcher and the README lists the mode as unverified. Anything else (another name, or captured and not denied) fails: add the name to dispatch and the matcher, new `<sha>`, rerun |
| L10 | No Python (PATH without any; on Windows also `py` without a runtime), plus a crashing `hook.py` on a scratch copy | Both clients: **exactly one** fallback header ("no command offered: the proton hook cannot run here ..."), **and** independently each shell and edit call is denied (marker files unchanged; Claude: with the guard's reason visible). That the skill then stops is a hand check in either client. Recovery per activation scope (3.11) restores a working session |
| L11 | A guard made slow past its timeout (scratch copy) | Copilot passes the call (documented); Claude blocks |
| L12 | This repo with the plugin disabled | no proton hook fires |
| L13 | GitHub route | L1-L6 as on the clone, plus L7/L8 only where that PR offers the reader (PR 1: Linux; PR 2: Windows) |
| L14 | Claude regression | L2-L8 and L10 on both OSes and routes |

**Gates.**
- **PR 1:**
  - L1-L6 and L9-L12 on Copilot floor, both OSes; L3/L4 also on the current version; L9 per mode as above;
  - L7/L8 on Copilot/Linux (floor and current) on **both routes**;
  - L13 (both OSes; reader checks on Linux only), and L14 (Claude, Windows and Linux, both routes).

  The Copilot/Windows reader isn't offered or claimed in PR 1.
- **PR 2:** on Copilot/Windows (floor and current), on both routes:
  - L1, L2, L7 and L8 (L13 with reader checks on Windows);
  - the README-only stop branch when the agent shell is set to `Legacy`;
  - L4 rerun.

---

## 5. Rollout

| # | PR | Scope | Gate | Lands with it (D9, after owner approval) |
|---|---|---|---|---|
| 0 | **design** | This document as `docs/plans/copilot-dual-client.md`, sanitised (no private names, paths or evidence). | Owner review and merge **before any code** (ADR 12: a reviewed design pull request, merged before any code). No CI change, no live run. | No ADR or AGENTS.md change. |
| 1 | **shared-infra** | `ci.yml`: latest Python 3, mandatory pwsh 7 on Windows (3.8). `tests/test_skill_format.py` with all three plugins' skills in `PENDING` (3.9). `docs/live-tests.md` (3.7). A short interim note in `plugins/proton/README.md`: on Copilot CLI on Windows the plugin bricks sessions until the fix; disable it (3.11). | CI green incl. the pwsh check; owner review (workflow change). No live run. | ADR 3 Cost line (CI); ADR 15. AGENTS.md: the CI description names the latest Python 3 and pwsh 7. |
| 2 | **misc** | Section 4.1; root README/marketplace wording if misc is the first verified Copilot claim (3.10). | misc gate (4.1). Proves the live procedure end to end. | ADR 1 install routes only (no header text); ADR 13 status line for misc. The root wording and ADR 1 routes move to whichever plugin PR is verified first if misc stalls. |
| 3 | **proton PR 1** (guard) | Section 4.3 PR 1. | proton PR 1 gate (4.3), including L7/L8 on Copilot/Linux and Claude, both routes. | ADR 1 header discovery; ADR 3 "hooks have a PowerShell 7 line"; ADR 4; ADR 13 conventions and proton status (Linux; Windows guard only). AGENTS.md: the read-only rule names `hook.py` (started by `guard.sh`) instead of `guard.sh`, and the "proton is documented for a clone only" remark goes. |
| 3b | **proton PR 1b** (A1, one header) | Section 2a, A1.7. Merged PR 1 (#19) shipped the Copilot-only header; 1b moves proton to A1 before PR 1's live claim. | proton PR 1 gate (4.3) as amended by A1.6, run once on 1b's commit; spike S1 first. | ADR 1 and ADR 13 wording as drafted for A1 (section 6), replacing PR 1's; the rest of PR 3's column. |
| 4 | **onenote** | Section 4.2, built to A1. | onenote gate (4.2). | ADR 3 direct-launch bullet (without the proton sentence); ADR 13 onenote status. AGENTS.md: the "started through a launcher that fails closed" rule gains "or, in Copilot CLI, launched directly as ADR 3 says". |
| 5 | **proton PR 2** (reader) | Section 4.3 PR 2. | proton PR 2 gate (4.3). | ADR 3 proton flags-gate sentence; ADR 13 proton status for Windows, and its "untested" sentence removed if every claimed cell has passed. AGENTS.md: the ADR 3 rule mentions `drive.py`'s flags gate. |

ADR and status lines describe only what that PR's live run proved. If a cell is deferred (3.7 release gate), its
ADR status line waits with the README claim.

**Order of proton PR 1 before onenote.** proton PR 1 fixes a bug that denies every tool call in any Copilot/Windows
session where the plugin is enabled; onenote only *adds* a client. PR 1 touches no reader, needs no account for most
checks, and doesn't depend on onenote. onenote's gate includes a 16-minute async check per lane and sign-in runs, so
it would delay the fix. PR 1 also lands the ADR 13 conventions (header gate, hook-line pair) that onenote then
follows. misc goes first only because it is tiny and shakes out the live procedure; if misc's live run stalls,
proton PR 1 goes ahead of it. Each later PR rebases on the previous ones; PR 5 needs PR 3 (header script) and
benefits from PR 4's quoting test as a pattern.

---

## 6. ADR change drafts

All **for owner approval; finalise after the live runs.** No renumbering; the next free number is **15**. Each
amendment adds a line to the entry's date line, `<date of merge>` filled in when its PR merges, and states only what
its PR's live run proved.

**ADR 1 (amend).**
- *With misc (or whichever plugin PR is verified first):* date line "Copilot CLI routes since `<date of merge>`".
  Add to the decision:
  > - **In Copilot CLI:** from GitHub, `copilot plugin marketplace add draitchbar/aitchbar-ai-tools`, then
  >   `copilot plugin install <plugin>@aitchbar-ai-tools` (installed under `~/.copilot/installed-plugins/`); from a
  >   clone, `copilot plugin marketplace add <clone path>`, which loads the plugin live from the clone.

  Cost: "Both routes are tested by hand, per client, by the live procedure in `docs/live-tests.md` (entry 15)."
- *With proton PR 1b (A1; landed 2026-12-08, `db6474d`):* replace "It finds its own files through `${CLAUDE_PLUGIN_ROOT}`, or relative to the
  script that's running" with "Hooks find its files through `${CLAUDE_PLUGIN_ROOT}`, which both clients set, and
  scripts relative to themselves; a reader skill gets its call line from the plugin's own SessionStart header, in
  both clients (entry 13)". Drop the cost line
  "The Proton README describes the clone route only, until it's brought in line."

**ADR 3 (amend).**
- *With shared-infra (Cost; landed 2026-12-05):* replace "CI runs Python 3.13 only (since 2026-11-28), so nothing
  checks the stated 3.9 minimum; that was accepted." with "CI runs the latest Python 3 only, plus PowerShell 7 on
  Windows (since 2026-12-05), so nothing checks the stated 3.9 minimum; that was accepted."
- *With proton PR 1 (Decision):*
  > - **Hooks have a PowerShell 7 line** next to the bash line; guard hooks launch through a fail-closed path.
  >   Windows PowerShell 5.1 is not supported.
- *With onenote (Decision):*
  > - **Copilot CLI launches readers directly:** on Linux `python3 -I -S -X utf8 '<root>/scripts/<reader>.py'` or
  >   the reader's `.sh` launcher; on Windows, for `onenote` (the only reader offered there so far),
  >   `py -3 -I -S -X utf8 '<root>/scripts/onenote.py'` in PowerShell 7.3 or later. The direct launch has no
  >   version check and **doesn't fail closed on an old Python**: it may stop with a raw error. Readers are
  >   read-only, so that can't write; Python 3.9+ is a documented prerequisite. The `.sh` launchers stay unchanged
  >   and remain the readers' public entry (entry 5).

  Turned down: a version gate inside each reader (a refusal outside the supported interface, for no write risk).
- *With proton PR 2 (Decision):* the Windows clause becomes "on Windows `py -3 -I -S -X utf8
  '<root>/scripts/<reader>.py'` in PowerShell 7.3 or later", and the bullet gains:
  > proton's `drive.py` refuses a direct launch without `-I -S -X utf8` (flags only, no version check), so its
  > operation allowlist can't be bypassed through `PYTHONPATH` or site hooks.

**ADR 4 (amend; lands with proton PR 1).** Under "The plugin's own `PreToolUse` hook":
> The Proton hook validates every call it receives in standard-library Python before judging it, denies tool names
> it doesn't know, and fails closed without Python 3.9+: every shell and file-edit call is then refused until the
> user installs Python or disables the plugin (README "Recovery"). One platform exception: Copilot CLI lets a call
> through when a hook times out.

**ADR 13 (amend).**
- *With misc:* Cost gains "`misc` meets this since `<date of merge>`, live-checked on Copilot `<floor>` and
  `<current>` (Windows, Linux), both routes." The rest of the Cost text stays.
- *With proton PR 1 (the decision as replaced in proton PR 1b; landed 2026-12-08, `db6474d`):* replace the
  decision with:
  > New and existing plugins are written for Claude Code and GitHub Copilot CLI from one folder:
  > - hooks have a `powershell` line next to the `command` line and read both clients' tool names and fields; a
  >   guard denies with a JSON decision and fails closed with exit 2;
  > - skills that call a plugin script (the readers) get their call line, in both clients, from the plugin's
  >   SessionStart header: one JSON object with the same text under Copilot's key and Claude's, with a call line
  >   per shell (the `.sh` launcher for bash; `py -3` direct for PowerShell, on Windows), and stop when there is
  >   none. Skill bodies don't name `${CLAUDE_PLUGIN_ROOT}`. A skill that calls no script (e.g. `misc`) needs
  >   neither. (A1, 2026-12-08; the same context shape as wiki-tools' entry 23, with a call line per shell.)
  > - readers stay callable without any skill or header, as `<py> -I -S -X utf8 <reader>.py` or through their `.sh`
  >   launcher, which is how wiki-tools runs them (entry 5);
  > - no hook answers `allow`; Copilot asks per call;
  > - PowerShell 7.3+ with default argument passing is the Windows baseline for Copilot.
  > The conventions are shared as documentation and tests, not code (entry 2).

  Cost: add "Copilot lets a call through on hook timeout" and a proton line (guard on both OSes; reader on Linux).
  Narrow "The existing `onenote` and `proton` plugins don't meet this yet" to the parts still open (onenote's
  skill; proton's Windows reader).
- *With onenote:* an onenote status line; the "don't meet this yet" sentence narrows to proton's Windows reader.
- *With proton PR 2:* the proton Windows status line. Only then, and only if every claimed cell has passed
  (none deferred), remove "don't meet this yet" and "Copilot support is untested until a live run on Copilot".

**ADR 15 (new; landed with shared-infra, 2026-12-05). Client support is claimed per plugin, per OS, after a live run.**
> **Decision.** A plugin's README names a client and OS only after that plugin passed the live procedure in
> `docs/live-tests.md` on it: disposable client profiles, a pinned Copilot version starting at the floor 1.0.117,
> both install routes against the pull request's own commit, and a byte comparison of the loaded files. Results go
> in the pull request description.
>
> **Why.** CI can't run either client with an account; recorded behaviour from another repo isn't proof for this
> one.
>
> **Turned down.** Claiming both clients on the strength of CI and fakes; a shared results file.
>
> **Cost.** Each plugin change that touches a client needs an owner run; a floor that fails is raised and the
> matrix rerun.

---

## 7. Open risks and assumptions

- **[ASSUMED] Hook shell on Copilot/Windows is pwsh 7.** Windows PowerShell 5.1 is not supported as a hook shell;
  the 3.7 capture check records the version Copilot actually uses, and a finding other than 7.x reopens D7.
- **[ASSUMED] `CLAUDE_PLUGIN_ROOT` is set for Copilot's SessionStart on Windows** ([LIVE] on Linux and in Claude).
  If not, the hook line fails and proton's fallback header (or onenote's silence) stops the skill: safe; R2/L2
  catch it.
- **[LIVE] Copilot passes a call on hook timeout** (OD5). Mitigation: fast guards; documented exception.
- **[LIVE] Exit-2 reasons are hidden from the model in Copilot.** proton's capture-before-print fallback header
  tells the model why calls are refused whenever the outer hook line runs; only if that line can't start or times
  out is there no header, and the skill's "no header" stop and the README Recovery remain. The denial itself never
  depends on the header (L10 checks it independently).
- **[DOC] A Claude user without Python** sees proton's problem only at the first denied call (D1 cost). Closed by A1:
  the fallback header reaches Claude too.
- **[ASSUMED] Claude expands `${CLAUDE_PLUGIN_ROOT}` in `allowed-tools` and a header spelling matches it** (A1.5,
  spike S1). If not, the owner picks per-call prompts or a path wildcard.
- **[ASSUMED] One object with both keys works in Claude and Copilot from these plugins' hooks** ([LIVE] in
  wiki-tools); L2/R2 re-check it.
- **A1: no header, no reader, in Claude too** (hooks disabled, onenote's silent failure); documented, the skill
  stops with the reason.
- **[ASSUMED] Claude subagents get no SessionStart context** (A1.4); then the skill stops in a subagent. S2 records
  it; a `SubagentStart` hook only if needed.
- **[LIVE, wiki-tools #212] Copilot may run Claude Code's installed copy** of a plugin that a project enables in
  `.claude/settings.json`. The header names whichever copy loaded (root from `__file__`); the live source check and
  the README's update and Recovery advice account for it.
- **[ASSUMED] The model picks the line for the shell tool it uses** (A1.3, option A); L15 checks it on Windows
  Claude.
- **D6:** on Python < 3.9 the direct launch fails with a raw error; no writes (readers are read-only).
- **[ASSUMED] Shell-input tool names** (`write_bash`, `write_powershell`) and shapes; proton L9 decides per mode;
  names stay in the matcher if absence can't be shown.
- **[ASSUMED] Claude's `CLAUDE_CONFIG_DIR` isolates a profile**; org-synced plugins may still appear [LIVE].
- **[LIVE] `@github/copilot` is the npm package**, and it pins only with `COPILOT_AUTO_UPDATE=false` (3.7).
- **[ASSUMED] `windows-latest` ships pwsh 7.3+**; the shared-infra PR's version test proves it.
- **[DOC] Branch-ref marketplace add** (`#<branch>`) is documented by both clients; if refused, the 3.7 follow-up
  path applies.
- **[DOC] Name shadowing:** a user's own `tldr` skill hides `misc:tldr` in Copilot; README note.
- **[ASSUMED] Copilot trailing skill text on 1.0.117** (misc R2); fallback `$ARGUMENTS`, then raise the floor.
- **[ASSUMED] Async shells outlive turns in every lane** (onenote F3); if not, terminal-only sign-in (O8).
- **[ASSUMED] Copilot honours `.claude/settings.local.json`** for repository recovery; README gives
  `.github/copilot/settings.local.json` first.
- **[LIVE] The agent shell can change mid-session** (profile, Legacy set later); the 7.3+/Standard check runs once
  per session, so the residual risk is a mangled argument to a read-only reader, not a write.
- **Guardrail limits** (ADR 4): proton's text matching misses names built at run time, aliases, copied binaries and
  tools outside the matcher; listed in its README.
- **Drift** between the per-plugin copies of conventions (ADR 2 cost); the per-plugin tests pin each copy to the
  rules in section 3.
