#!/usr/bin/env python3
"""Сборка системных инструкций MAW из установленной копии блока."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

TAG = re.compile(rb"^</?engineering_character>\r?$", re.MULTILINE)
BLOCK = Path(__file__).resolve().parent / "engineering_character.md"
PAGE_BYTES = 6144


def engineering_block(path):
    data = path.read_bytes().replace(b"\r\n", b"\n")
    tags = list(TAG.finditer(data))
    if len(tags) != 2 or tags[0][0] != b"<engineering_character>" or tags[1][0] != b"</engineering_character>":
        raise ValueError(f"expected exactly one engineering_character block in {path}")
    start, end = tags
    if not data[start.end():end.start()].strip():
        raise ValueError(f"empty engineering_character block in {path}")
    block = data[start.start():end.end()]
    block.decode("utf-8")
    return block


def digest(block):
    return hashlib.sha256(block).hexdigest()


def context_file(path):
    if path.resolve(strict=True) != path or not path.is_file() or path.is_symlink():
        raise ValueError(f"expected a direct context file: {path}")
    data = path.read_bytes()
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    if not text.strip():
        raise ValueError(f"empty context file: {path}")
    return text, digest(data)


def domain_names(task, extra):
    header = re.split(r"(?m)^##[ \t]", task, maxsplit=1)[0]
    fields = re.findall(r"(?im)^[ \t]*Domains[ \t]*:(.*)$", header)
    if len(fields) > 1:
        raise ValueError("duplicate Domains header")
    names = [name.strip() for name in fields[0].split(",")] if fields else []
    names.extend(extra)
    if any(not re.fullmatch(r"[\w-][\w.-]*", name) for name in names):
        raise ValueError("invalid domain name")
    return list(dict.fromkeys(names))


def host_sources(args, block):
    """Read the pinned role from the installation and the task overlay from the active checkout."""
    if not re.fullmatch(r"TASK-[0-9]{3,}", args.task) or not re.fullmatch(r"[a-f0-9]{32}", args.context_id):
        raise ValueError("expected a task ID and a fresh 32-hex context ID")
    root = Path.cwd().resolve()
    install = BLOCK.parent.parent
    task_dir = root / "maw" / "tasks" / "in_progress" / args.task
    task, task_hash = context_file(task_dir / "task.md")
    role = f"agents/{args.stem}.md"
    sources = [("scripts/engineering_character.md", block, digest(block))]
    text, raw_hash = context_file(install / role)
    sources.append((role, text.encode(), raw_hash))

    domains = domain_names(task, args.domain)
    overlay = root / "maw" / "project-context"
    if overlay.exists() or overlay.is_symlink():
        files = [overlay / "README.md"]
        files.extend(overlay / "domains" / (name + ".md") for name in domains)
        guidance = overlay / role
        if guidance.exists() or guidance.is_symlink():
            files.append(guidance)
        for path in files:
            text, raw_hash = context_file(path)
            text = text.replace("{PCTX}", overlay.as_posix()).replace("{TASK_DIR}", task_dir.as_posix())
            text = text.replace("<stem>", args.stem)
            sources.append((path.relative_to(root).as_posix(), text.encode(), raw_hash))
    elif domains:
        raise ValueError("requested a domain without a project context overlay")

    identity = [str(install), str(root), args.task, task_hash, args.stem, args.context_id,
                [(name, raw_hash) for name, _, raw_hash in sources]]
    return sources, digest(json.dumps(identity).encode())


def boundary(data, limit):
    """Prefer a nearby line break. A long line may span pages, never a UTF-8 character."""
    newline = data.rfind(b"\n", limit * 3 // 4, limit)
    if newline >= 0:
        return newline + 1
    while limit and data[limit] & 0xC0 == 0x80:
        limit -= 1
    return limit


def host_context(args, block):
    sources, identity = host_sources(args, block)
    pages = []
    for name, data, _ in sources:
        offset = 0
        while offset < len(data):
            chunk = data[offset:offset + PAGE_BYTES + 1]
            if len(chunk) > PAGE_BYTES:
                chunk = chunk[:boundary(chunk, PAGE_BYTES)]
            pages.append((name, chunk))
            offset += len(chunk)
    codes = [digest(f"{identity}/{i}".encode() + chunk)[:12]
             for i, (_, chunk) in enumerate(pages, 1)]
    if args.mode == "verify-host":
        received = json.load(sys.stdin.buffer)
        if not isinstance(received, list) or len(received) != len(codes):
            raise ValueError(f"expected exactly {len(codes)} host context pages")
        for index, (actual, expected) in enumerate(zip(received, codes), 1):
            if actual != expected:
                raise ValueError(f"incomplete or stale host context page {index}")
        print(json.dumps({"sha256": identity, "pages": len(pages),
                          "sources": [name for name, _, _ in sources]}))
        return

    if not 1 <= args.page <= len(pages):
        raise ValueError("host context page out of range")
    name, data = pages[args.page - 1]
    code = codes[args.page - 1]
    mid = boundary(data, len(data) // 2)
    # A head/tail tool preview can preserve both outer markers and lose the middle.
    sys.stdout.buffer.write(
        f"MAW BEGIN {args.page}/{len(pages)} {code[:4]} {name}\n".encode() + data[:mid]
        + f"\nMAW MID {code[4:8]}\n".encode() + data[mid:] + f"\nMAW END {code[8:]}\n".encode()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("digest")
    prefix = modes.add_parser("prefix")
    prefix.add_argument("output", type=Path)
    for mode in ("verify-native", "claude", "codex"):
        command = modes.add_parser(mode)
        command.add_argument("sha256")
        command.add_argument("role", type=Path)
        if mode != "verify-native":
            command.add_argument("output", type=Path)
    for mode in ("host-page", "verify-host"):
        command = modes.add_parser(mode, allow_abbrev=False)
        command.add_argument("sha256")
        command.add_argument("task")
        command.add_argument("stem", choices=("planner", "implementer", "fixer"))
        command.add_argument("context_id")
        if mode == "host-page":
            command.add_argument("page", type=int)
        command.add_argument("--domain", action="append", default=[])
    args = parser.parse_args()
    try:
        if args.mode in ("host-page", "verify-host") and BLOCK.resolve(strict=True) != BLOCK:
            raise ValueError("indirect engineering block")
        block = engineering_block(BLOCK)
        if args.mode == "digest":
            print(digest(block))
            return
        if args.mode == "prefix":
            payload = block + b"\n\n"
        else:
            if digest(block) != args.sha256:
                raise ValueError("engineering_character SHA-256 changed since preflight")
            if args.mode in ("host-page", "verify-host"):
                host_context(args, block)
                return
            role = args.role.read_bytes().replace(b"\r\n", b"\n")
            if args.mode == "verify-native":
                frontmatter = re.match(rb"\A---\n.*?\n---\n\n?", role, re.DOTALL)
                if not frontmatter or not role[frontmatter.end():].startswith(block + b"\n\n"):
                    raise ValueError("native role has a missing or stale prefix; reinstall MAW and restart the host")
                return
            if not role.strip():
                raise ValueError("empty stage role")
            payload = block + b"\n\n" + role
            text = payload.decode("utf-8")
            if args.mode == "codex":
                payload = ("developer_instructions = " + json.dumps(text, ensure_ascii=False) + "\n").encode("utf-8")
        with args.output.open("xb") as stream:
            stream.write(payload)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"maw stage system: {error}\n")


if __name__ == "__main__":
    main()
