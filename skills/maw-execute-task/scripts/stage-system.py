#!/usr/bin/env python3
"""Сборка системных инструкций MAW из установленной копии блока."""

import argparse
import hashlib
import json
from pathlib import Path
import re

TAG = re.compile(rb"^</?engineering_character>\r?$", re.MULTILINE)
BLOCK = Path(__file__).resolve().parent / "engineering_character.md"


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
    args = parser.parse_args()
    try:
        block = engineering_block(BLOCK)
        if args.mode == "digest":
            print(digest(block))
            return
        if args.mode == "prefix":
            payload = block + b"\n\n"
        else:
            if digest(block) != args.sha256:
                raise ValueError("engineering_character SHA-256 changed since preflight")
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
    except (OSError, ValueError) as error:
        parser.exit(1, f"maw stage system: {error}\n")


if __name__ == "__main__":
    main()
