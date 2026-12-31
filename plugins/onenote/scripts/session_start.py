"""session_start.py: the onenote plugin's only hook (SessionStart, in Claude
Code and Copilot CLI; Python standard library only).

Prints the session header: how to run the reader from each shell the agent
may call it from, or why no command is offered. One JSON line with the text
under both clients' keys (Copilot's top-level additionalContext, Claude's
hookSpecificOutput), ASCII, LF; exit 0. The hook lines in hooks.json start
it and stay silent if it fails (the header is fail-open; nothing else hangs
on it). It doesn't read stdin: the payload isn't needed.

The code keeps to syntax older Pythons parse, so that an interpreter older
than 3.9 prints "no command offered" rather than a syntax error.
"""

import json
import os
import re
import sys

LABEL = "OneNote reader (onenote plugin):"
NEEDS = (3, 9)
README_SECTION = "Session header"

_QUOTES = re.compile("[\"'‘-‟\x00-\x1f\x7f-\x9f]")


def plugin_root(here):
    """The plugin folder: the parent of this script's folder, not resolved
    (8.3 names and links kept), with forward slashes."""
    return os.path.dirname(os.path.dirname(os.path.abspath(here))).replace("\\", "/")


def header_text(windows, root, version):
    """The session header for a plugin at root (forward slashes): a call line
    per shell the agent may call the reader from, or "no command offered"
    for every shell."""
    if tuple(version[:2]) < NEEDS:
        reason = "the onenote hook's Python is %d.%d and it needs 3.9 or later" % tuple(version[:2])
    elif _QUOTES.search(root):
        reason = "the plugin's folder path holds a quote or a control character"
    elif windows and not re.match("[A-Za-z]:/", root):
        reason = "the plugin's folder isn't on a drive-letter path"
    else:
        lines = [LABEL, "Load the onenote:reader skill before the first reader call; it says how to use the lines below.",
                 "Run the reader from bash as: bash '%s/scripts/onenote.sh'" % root]
        if windows:
            lines.append("That line is for a bash tool (Claude Code's Bash tool, Git Bash); never run it from PowerShell.")
        lines += ["The skill writes this call as {onenote}.",
                  "Quoting: bash; write the command word and --option names bare, put every value in single quotes, and "
                  "write a ' inside one as '\\''."]
        if windows:
            lines += [
                "Run the reader from PowerShell as: py -3 -I -S -X utf8 '%s/scripts/onenote.py'" % root,
                "That line is for PowerShell 7.3 or later (Copilot CLI's shell, Claude Code's PowerShell tool); never "
                "run it from bash or cmd.exe. Before the first call in a session, check the shell as the skill says.",
                "Quoting: PowerShell; write the command word and --option names bare, put every value in single quotes, "
                "double every ' inside one (also "
                "‘ ’ ‚ ‛), and write an empty argument as ''.",
                "Sign-in in the user's own terminal: the PowerShell line above, in PowerShell 7 (never cmd.exe)."]
        else:
            lines.append("Sign-in in the user's own terminal: the bash line above, in bash.")
        return "\n".join(lines)
    return ("%s no command offered: %s. Don't run the reader in this session; see the onenote README "
            "\"%s\"." % (LABEL, reason, README_SECTION))


def header_line(text):
    """The text under both clients' keys: one ASCII JSON line and LF (spelled
    out, so the key order holds on any Python)."""
    t = json.dumps(text, ensure_ascii=True)
    return ('{"additionalContext": %s, "hookSpecificOutput": {"hookEventName": "SessionStart", '
            '"additionalContext": %s}}\n' % (t, t))


def main(argv):
    out = header_line(header_text(os.name == "nt", plugin_root(__file__), sys.version_info))
    sys.stdout.buffer.write(out.encode("ascii"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
