"""The format of every plugin skill, plugins/*/skills/*/SKILL.md
(docs/plans/copilot-dual-client.md, 3.9): a frontmatter that Claude Code and
Copilot CLI's strict YAML both read the same way, and a body that relies on
neither `${CLAUDE_PLUGIN_ROOT}` nor `` !`cmd` `` outside Claude's call-form
line. The reader is strict and our own: the splitter in test_agent_skills.py
overwrites duplicate keys and skips malformed lines.

Skills not yet converted are in PENDING and must still fail; each plugin's
pull request removes its own entry, so the set only shrinks. A new skill is
picked up by the glob and must pass."""

import re

import pytest
from conftest import REPO

SKILLS = sorted(REPO.glob("plugins/*/skills/*/SKILL.md"))
PENDING = {"misc/tldr", "onenote/reader", "proton/drive"}

KEYS = {"name", "description", "allowed-tools", "disable-model-invocation", "user-invocable"}
ROOT = "${CLAUDE_PLUGIN_ROOT}"
KEY_LINE = re.compile(r"([a-z-]+):(?: (.+))?")
ITEM_LINE = re.compile(r"  - (.+)")
BASH_ITEM = re.compile(r"Bash\([^()]*\)")
DESCRIPTION = re.compile(r'"((?:[^"\\]|\\["\\])*)"')
CALL_LINE = re.compile(r'bash "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/[A-Za-z0-9._-]+\.sh"')
BOOLEANS = {"disable-model-invocation", "user-invocable"}
SLUG = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
YAML_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "y", "n"}
NONPRINT = re.compile("[^\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")  # YAML 1.2 printable, no tab


def skill_id(path):
    return "%s/%s" % (path.parents[2].name, path.parent.name)


def load(path):
    """The file's text as the clients get it: UTF-8, no newline translation."""
    return path.read_bytes().decode("utf-8")


def lint(text, folder):
    """The rule breaks in one SKILL.md's text; none means it passes."""
    if "\r" in text:
        return ["CR in file: LF line endings only"]
    if not text.startswith("---\n"):
        return ["file does not start with ---"]
    lines = text.split("\n")
    if "---" not in lines[1:]:
        return ["frontmatter has no closing ---"]
    end = lines.index("---", 1)
    errors, fields, items, key = [], {}, [], None
    for n, line in enumerate(lines[1:end], 2):
        if line != line.rstrip():
            errors.append("line %d: trailing whitespace" % n)
        item, pair = ITEM_LINE.fullmatch(line), KEY_LINE.fullmatch(line)
        if item and key == "allowed-tools":
            items.append(item.group(1))
            continue
        if ROOT in line:
            errors.append("line %d: %s outside allowed-tools items" % (n, ROOT))
        if not pair:
            errors.append("line %d: not `key: value` or an allowed-tools item: %r" % (n, line))
            key = None
            continue
        key, value = pair.groups()
        if key not in KEYS:
            errors.append("line %d: unknown key %r" % (n, key))
        elif key in fields:
            errors.append("line %d: duplicate key %r" % (n, key))
        elif (value is None) != (key == "allowed-tools"):
            errors.append("line %d: %s needs %s" % (n, key, "a list of items, no value" if key == "allowed-tools" else "a value"))
        elif key in BOOLEANS and value not in ("true", "false"):
            errors.append("line %d: %s is not exactly true or false" % (n, key))
        fields.setdefault(key, value)
    name = fields.get("name")
    if name != folder:
        errors.append("name %r is not the folder name %r" % (name, folder))
    if not SLUG.fullmatch(name or "") or name in YAML_WORDS:
        errors.append("name %r is not a plain lowercase slug" % name)
    m = DESCRIPTION.fullmatch(fields.get("description") or "")
    if not m:
        errors.append('description is not one double-quoted scalar with only \\" and \\\\ escapes')
    elif NONPRINT.search(m.group(1)):
        errors.append("description has a character outside YAML's printable set")
    elif not 1 <= len(re.sub(r'\\(["\\])', r"\1", m.group(1))) <= 1024:
        errors.append("description is not 1-1024 characters")
    if "allowed-tools" in fields and not items:
        errors.append("allowed-tools has no items")
    errors += ["allowed-tools item is not one Bash(...) form: %r" % i for i in items if not BASH_ITEM.fullmatch(i)]
    errors += ["allowed-tools item is not YAML-safe (`: `, ` #`, non-printable character): %r" % i
               for i in items if ": " in i or " #" in i or NONPRINT.search(i)]
    body = lines[end + 1:]
    if any("!`" in line for line in body):
        errors.append("body has !` (Copilot runs no `!` commands)")
    roots = [line for line in body if ROOT in line]
    errors += ["body line has %s but is not the call-form line: %r" % (ROOT, r) for r in roots if not CALL_LINE.fullmatch(r)]
    if sum(bool(CALL_LINE.fullmatch(r)) for r in roots) > 1:
        errors.append("body has more than one call-form line")
    return errors


# --- the repo's skills -------------------------------------------------------

def test_skills_found():
    assert len(SKILLS) >= 3


def test_pending_skills_exist():
    assert PENDING <= {skill_id(p) for p in SKILLS}


@pytest.mark.parametrize("path", SKILLS, ids=skill_id)
def test_skill_format(path):
    errors = lint(load(path), path.parent.name)
    if skill_id(path) in PENDING:
        assert errors, "%s passes the lint now: remove it from PENDING" % skill_id(path)
    else:
        assert errors == []


# --- the reader --------------------------------------------------------------

VALID = """---
name: demo
description: "Say \\"hi\\" with a back\\\\slash."
allowed-tools:
  - Bash(bash "${CLAUDE_PLUGIN_ROOT}/scripts/demo.sh" *)
disable-model-invocation: true
user-invocable: true
---

# Demo

```
bash "${CLAUDE_PLUGIN_ROOT}/scripts/demo.sh"
```

Add the command after it: `status`, `list <folder>`.
"""


DESC = 'description: "Say \\"hi\\" with a back\\\\slash."'


def test_valid_sample_passes():
    assert lint(VALID, "demo") == []
    assert lint(VALID.replace(DESC, 'description: "%s"' % ("x" * 1022 + '\\"\\\\')), "demo") == []
    assert lint(VALID.replace(DESC, 'description: "---"'), "demo") == []
    assert lint(VALID.replace("user-invocable: true", "user-invocable: false"), "demo") == []


def test_crlf_file_fails(tmp_path):
    p = tmp_path / "SKILL.md"
    p.write_bytes(VALID.replace("\n", "\r\n").encode("utf-8"))
    assert lint(load(p), "demo") == ["CR in file: LF line endings only"]


ITEM = '  - Bash(bash "${CLAUDE_PLUGIN_ROOT}/scripts/demo.sh" *)'
CALL = 'bash "${CLAUDE_PLUGIN_ROOT}/scripts/demo.sh"\n'


@pytest.mark.parametrize("old, new, error", [
    ("---\nname", "name", "does not start with ---"),
    ("---\nname", "\ufeff---\nname", "does not start with ---"),
    ("true\n---\n", "true\n", "no closing ---"),
    ("user-invocable", "argument-hint", "unknown key 'argument-hint'"),
    ("user-invocable", "name: demo\nuser-invocable", "duplicate key 'name'"),
    ("name: demo", " name: demo", "not `key: value`"),
    ("name: demo", "name:\tdemo", "not `key: value`"),
    ("name: demo", "name: demo ", "trailing whitespace"),
    ("name: demo", "name:", "name needs a value"),
    ("name: demo\n", "name: demo\n  - Bash(x)\n", "not `key: value`"),
    ("name: demo", "name: other", "not the folder name"),
    ("name: demo", "name: true", "not a plain lowercase slug"),
    ("name: demo", "name: Demo", "not a plain lowercase slug"),
    ("user-invocable: true", "user-invocable: [true]", "not exactly true or false"),
    ("user-invocable: true", "user-invocable: true # comment", "not exactly true or false"),
    ("user-invocable: true", "user-invocable: \ttrue", "not exactly true or false"),
    ("user-invocable: true", "user-invocable: true ", "trailing whitespace"),
    ("user-invocable: true", "user-invocable: yes", "not exactly true or false"),
    (DESC, "description: Say hi.", "not one double-quoted scalar"),
    (DESC, 'description: "Say\\nhi."', "not one double-quoted scalar"),
    (DESC, 'description: "Say "hi"."', "not one double-quoted scalar"),
    (DESC, 'description: "Say\x00hi."', "outside YAML's printable set"),
    (DESC, 'description: "Say\x7fhi."', "outside YAML's printable set"),
    (DESC, 'description: "Say\x80hi."', "outside YAML's printable set"),
    (DESC, 'description: ""', "not 1-1024"),
    (DESC, 'description: "%s"' % ("x" * 1025), "not 1-1024"),
    (DESC, 'description: "Run %s/scripts/demo.sh."' % ROOT, "outside allowed-tools items"),
    ("allowed-tools:\n" + ITEM, "allowed-tools: Bash(x)", "allowed-tools needs a list"),
    (ITEM + "\n", "", "allowed-tools has no items"),
    (ITEM, "  - Bash(ok) shell(*)", "not one Bash(...) form"),
    (ITEM, "  - shell(*)", "not one Bash(...) form"),
    (ITEM, "  - Bash(ok: bad)", "not YAML-safe"),
    (ITEM, "  - Bash(ok # bad)", "not YAML-safe"),
    (ITEM, "  - Bash(ok\tbad)", "not YAML-safe"),
    (ITEM, "  - Bash(ok\uffffbad)", "not YAML-safe"),
    ("# Demo", "Today: !`date`", "body has !`"),
    ('demo.sh"\n```', 'demo.sh" status\n```', "not the call-form line"),
    ("Add the command", "See `%s/docs/setup.md`. Add the command" % ROOT, "not the call-form line"),
    (CALL, CALL + CALL, "more than one call-form line"),
])
def test_rule_break_fails(old, new, error):
    assert old in VALID
    errors = lint(VALID.replace(old, new, 1), "demo")
    assert any(error in e for e in errors), errors
