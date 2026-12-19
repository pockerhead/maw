"""Install the lead-session MAW pointer without rewriting surrounding project rules."""
import argparse
import codecs
import hashlib
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


BEGIN = '<!-- MAW:BEGIN -->'
END = '<!-- MAW:END -->'
BUDGET = 32 * 1024


def guidance(host, root):
    return f'''{BEGIN}
**MAW · {host} lead only.** Use MAW for nontrivial features, fixes and refactors
even when unnamed. Before editing, read `{root}/skills/maw-execute-task/SKILL.md`
in full (in sections) and `maw/settings.json` if present. Honor `auto_invoke_guard`
and all approvals. Match the requested task or use `maw-tasks` for intake.
Workers never start a pipeline.

With `adaptive_sequential: true` and `orchestrator_role: "engineer"`, take eligible
planner, implementer and fixer stages yourself. Follow Host engineering. Check
role and PCTX pages (README, domains, role guidance) before each `--host-stage`.
Keep reviews and QA independent.
{END}'''


def read_target(path):
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or path.is_symlink():
        raise ValueError(f"{path} must be a regular, unlinked file")
    return path.read_bytes(), stat.S_IMODE(meta.st_mode)


def managed_lines(path, lines, offset):
    markers = []
    fence = None
    for i, line in enumerate(lines):
        text = line.rstrip('\r\n')
        if text.strip() in (BEGIN, END):
            if fence or i < offset or text != text.lstrip():
                raise ValueError(f"misplaced MAW marker in {path}")
            markers.append((i, text.rstrip()))
        if fence:
            if re.fullmatch(r' {0,3}' + fence + r'[ \t]*', text):
                fence = None
        else:
            match = re.match(r' {0,3}(`{3,}|~{3,})', text)
            if match:
                fence = match[1][0] + '{' + str(len(match[1])) + ',}'
    if not markers:
        return None
    if [m for _, m in markers] != [BEGIN, END]:
        raise ValueError(f"ambiguous MAW markers in {path}")
    return markers[0][0], markers[1][0]


def render(path, original, block):
    raw = original or b''
    bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b''
    text = raw[len(bom):].decode('utf-8')
    if '\0' in text:
        raise ValueError(f"unexpected NUL in {path}")
    match = re.search(r'\r?\n', text)
    nl = match.group() if match else '\n'
    lines = text.splitlines(keepends=True)
    # Keep YAML front matter at the beginning of the file.
    offset = 0
    if lines and lines[0].rstrip('\r\n') == '---':
        for i in range(1, len(lines)):
            if lines[i].rstrip('\r\n') in ('---', '...'):
                offset = i + 1
                break

    span = managed_lines(path, lines, offset)
    if span:
        start, stop = span
        if start == offset:
            # Even the final newline on the closing marker belongs to the project.
            ending = lines[stop][len(lines[stop].rstrip('\r\n')):]
            lines[start:stop + 1] = [block.replace('\n', nl) + ending]
            return bom + ''.join(lines).encode()
        # A previously managed block may have drifted below the visible prefix.
        del lines[start:stop + 1]

    header = ''.join(lines[:offset])
    if header and not header.endswith('\n'):
        header += nl
    body = ''.join(lines[offset:])
    prefix = header + block.replace('\n', nl) + nl
    if body and not body.startswith(('\n', '\r')):
        prefix += nl
    return bom + (prefix + body).encode()


def replace_target(path, old, mode, new):
    if old == new:
        print(f"  {path} (MAW instructions unchanged)")
        return
    f = tempfile.NamedTemporaryFile(dir='.', prefix=f'.{path.name}.maw-', delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(new)
        if mode is not None:
            tmp.chmod(mode)
        if read_target(path) != (old, mode):
            raise ValueError(f"{path} changed during installation")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    print(f"  {path} (MAW instructions {'created' if old is None else 'updated'})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('codex', choices=('0', '1'))
    parser.add_argument('claude', choices=('0', '1'))
    parser.add_argument('--apply', metavar='PREFLIGHT')
    args = parser.parse_args()
    targets = []
    if args.codex == '1':
        targets.append((Path('AGENTS.md'), guidance('Codex', '.agents')))
    if args.claude == '1':
        targets.append((Path('CLAUDE.md'), guidance('Claude Code', '.claude')))

    pending = []
    fingerprint = hashlib.sha256()
    for path, block in targets:
        old, mode = read_target(path)
        new = render(path, old, block)
        if path.name == 'AGENTS.md' and len(new) > BUDGET:
            reminder = "Read the rest of this long AGENTS.md from disk before editing."
            new = render(path, old, block.replace(END, reminder + '\n' + END))
        if old is not None and old != new and not mode & 0o222:
            raise ValueError(f"{path} is read-only")
        fingerprint.update(f'{path}:{mode}:'.encode() + hashlib.sha256(old or b'').digest())
        pending.append((path, old, mode, new))
    if args.apply is None:
        print(fingerprint.hexdigest())
        return
    if fingerprint.hexdigest() != args.apply:
        raise ValueError("project instructions changed during installation")
    if args.claude == '1' and not Path('CLAUDE.md').exists() and Path('AGENTS.md').exists():
        print("Warning: creating CLAUDE.md can disable Claude Code's AGENTS.md fallback. "
              "Review whether to import @AGENTS.md.", file=sys.stderr)
    for path, old, mode, new in pending:
        replace_target(path, old, mode, new)
        if path.name == 'AGENTS.md':
            if len(new) > BUDGET:
                print(f"Warning: AGENTS.md is {len(new)} bytes. Codex's default project_doc_max_bytes "
                      "is 32768 (32 KiB). Move details to linked files or raise the limit.", file=sys.stderr)
            if Path('AGENTS.override.md').exists():
                print("Warning: AGENTS.override.md takes precedence over AGENTS.md in Codex.", file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"MAW project instructions: {error}. Resolve this or use --no-instructions.")
