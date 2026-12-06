---
name: tldr
description: "Write an extremely concise, scannable TL;DR of a coding agent's response (the latest one by default), pasted text, or a file. Use when the user asks for a tldr / tl;dr, says a response is too long, or asks for the gist or short version of something the coding agent wrote. Optional text after the skill name: a pointer to a response (e.g. your plan above), a file path, pasted text, or a language (e.g. in Danish)."
---

# TL;DR

Be extremely concise. Sacrifice grammar for the sake of concision and readability.

## What to summarize

Work out the source from the text after the skill name, or the message that asked for this:

- **Nothing**: the latest *substantial* coding agent response in this session. Skip short acknowledgements, status lines
  ("Done, pushed.") and the reply that asked for this TL;DR. If the context was compacted and nothing substantial came
  after, summarize the compaction summary.
- **Pasted text**: that text, whoever wrote it.
- **A pointer** ("the one before", "your plan above", "the review findings"): the response it names.
- **A file path**: read the file and summarize it.

Don't fetch URLs or artifacts; say that's out of scope. If the source isn't obvious (e.g. two candidate responses),
start with a short pointer line such as `re: plan for misc plugin` rather than asking.

## How to write it

- Readability and scannability first. Let the shape follow the content:
  - one point → one line, no bullet
  - several parallel points → bullets
  - distinct groups → a few bold labels with bullets under them
  Never a one-bullet list.
- Fragments, not sentences. Drop articles, filler, hedges and pleasantries. `→`, `=`, `/` and `+` are fine where
  they read faster than words.
- Emojis are fine when they help scanning, e.g. as markers that make status or kind visible at a glance (✅ done,
  ⚠️ risk, ❌ blocked, ➡️ next step). Use them consistently and sparingly; never as decoration.
- Keep the hard facts: decisions, numbers, names, file paths, commands, next actions, open questions. Drop
  reasoning, background and repetition.
- Much shorter than the source; never longer. No fixed length.
- No preamble ("Here's the TL;DR"), no closing line, no offer to expand.
- Same language as the source, unless the user asks for another (e.g. "in Danish").

This is one-shot: it changes only this reply, not how later answers are written.
