# misc — small everyday helpers

Small skills that don't need a plugin of their own. No scripts, hooks or prerequisites.

## Skills

### `misc:tldr`

An extremely concise, scannable TL;DR, in the spirit of Matt Pocock's "Be extremely concise. Sacrifice grammar for
the sake of concision and readability."

```
/misc:tldr                       the latest substantial response in this session
/misc:tldr your plan above       a response you point at
/misc:tldr path/to/report.md     a file
/misc:tldr <pasted text>         any text
/misc:tldr in Danish             override the language (default: the source's)
```

Claude also uses it on its own when you ask for a "tldr" or say a response is too long. It is one-shot: later
answers keep their normal style.
