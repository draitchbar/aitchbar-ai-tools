# Security policy

## Reporting a vulnerability

Report it privately through GitHub: the repo's **Security** tab, **Report a vulnerability**
(<https://github.com/draitchbar/aitchbar-ai-tools/security/advisories/new>). Please don't open a public issue,
pull request or discussion about it.

Include what you found, how to reproduce it, and which plugin and platform (Linux, or Windows with Git Bash) it
affects. Leave out real tokens, account names and file contents: use made-up values.

This is a personal project maintained on a best-effort basis. Expect an acknowledgement within a week; a fix, if
one is needed, lands on `main` through a pull request and the advisory is published after it.

## Supported versions

Only the current `main`. There are no releases; machines load the plugins from a clone of `main`.

## Scope

In scope: anything in this repo that could expose a user's data or credentials, or let a plugin do more than it
says, for example

- the `onenote` reader writing to OneNote, or leaking its Microsoft Graph token or exported pages;
- the `proton` reader running a Proton Drive operation outside its read-only allowlist, or leaking its session;
- a script or hook that runs untrusted input as code, or the CI workflows exposing the repo's secrets.

The `proton` plugin's operation allowlist and its guard hook keep Claude from changing your Drive by accident.
They are guardrails, not a security boundary against a determined local user or a prompt that is already running
arbitrary commands; a way around them is still worth reporting, but it is a hardening issue rather than a
vulnerability.

Out of scope: bugs in Claude Code, Microsoft Graph, the `proton-drive` CLI or other third-party software (report
those to their maintainers), and anything that needs an already compromised machine or account.
