#!/usr/bin/env python3
"""Inventory local Claude-compatible launchers without executing them."""

import argparse
from collections import Counter
from fnmatch import fnmatchcase
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


DEFAULT_GLOBS = ("claude-*", "claudex*")
NAME = re.compile(r"[A-Za-z0-9_-]+(?:\.cmd)?")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\[\]-]{0,127}")
VAR = r"[A-Za-z_][A-Za-z_0-9]*"
SHELL_ASSIGN = re.compile(rf"\s*(?:export\s+)?({VAR})=(.*?)\s*")
CMD_ASSIGN = re.compile(rf'\s*@?set\s+"({VAR})=(.*?)"\s*', re.I)
SHELL_DEFAULT = re.compile(rf"\$\{{({VAR}):-([^}}]+)\}}")
REFERENCE = re.compile(rf"\$({VAR})|\$\{{({VAR})\}}|%({VAR})%")
DELEGATE = re.compile(r'(?:[/\\]|%~dp0)([A-Za-z0-9_-]+(?:\.cmd)?)"?\s+(?:"\$@"|%\*)\s*$', re.ASCII)
CMD_DEFAULT = re.compile(rf'\s*@?if\s+not\s+defined\s+({VAR})\s+set\s+"\1=(.*?)"\s*', re.I)
FIELDS = {"ANTHROPIC_MODEL": "main", "ANTHROPIC_CUSTOM_MODEL_OPTION": "custom"}
FIELDS.update({f"ANTHROPIC_DEFAULT_{tier}_MODEL": tier.lower()
               for tier in ("HAIKU", "SONNET", "OPUS", "FABLE")})


def endpoint(value):
    try:
        url = urlsplit(value)
        if (url.scheme not in {"http", "https"} or not url.hostname
                or url.username is not None or not re.fullmatch(r"[a-zA-Z0-9.:-]+", url.hostname)):
            return None
        host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
        return f"{url.scheme}://{host}" + (f":{url.port}" if url.port else "")
    except ValueError:
        return None


def inspect_launcher(path):
    values, declared, delegates = {}, {}, set()
    is_cmd = path.suffix == ".cmd"
    with path.open("rb") as stream:
        lines = stream.read(65537)
    if len(lines) > 65536:
        return {}, {"file"}, None, None
    for line in lines.decode("utf-8-sig").splitlines():
        match = (CMD_ASSIGN if is_cmd else SHELL_ASSIGN).fullmatch(line)
        default_cmd = CMD_DEFAULT.fullmatch(line) if is_cmd and not match else None
        if default_cmd:
            match = default_cmd
        if not match:
            # Recognize simple tail delegation only; never run or source a wrapper.
            if re.match(r'^\s*(?:exec\s|@?call\s|@?")', line, re.I):
                target = DELEGATE.search(line)
                if target:
                    delegates.add(target[1])
            continue
        key, value = match.groups()
        if is_cmd:
            key = key.upper()
        elif value[:1] == value[-1:] and value.startswith(('"', "'")):
            value = value[1:-1] if not (value.startswith("'") and "$" in value) else ""
        default = SHELL_DEFAULT.fullmatch(value) if not is_cmd else None
        ref = REFERENCE.fullmatch(value)
        if default:
            value = default[2]  # Declared default, not the current environment.
        elif ref:
            ref_key = next(part for part in ref.groups() if part is not None)
            value = values.get(ref_key.upper() if is_cmd else ref_key)
        elif not (IDENT.fullmatch(value) or (key == "ANTHROPIC_BASE_URL" and endpoint(value))):
            value = None
        if key in FIELDS or key == "ANTHROPIC_BASE_URL":
            declared[key] = value if key not in declared or declared[key] == value else None
        values[key] = value if key not in values or values[key] == value else None
    # Batch IF branches and wrapper logic are deliberately not evaluated.
    models = {field: declared[key] for key, field in FIELDS.items()
              if declared.get(key) and IDENT.fullmatch(declared[key])}
    origin = endpoint(declared.get("ANTHROPIC_BASE_URL") or "")
    unresolved = {field for key, field in FIELDS.items() if key in declared and field not in models}
    if "ANTHROPIC_BASE_URL" in declared and not origin:
        unresolved.add("endpoint")
    return models, unresolved, origin, next(iter(delegates)) if len(delegates) == 1 else None


def inventory(folder, patterns=DEFAULT_GLOBS):
    entries = {}
    if not folder.is_dir():
        return entries
    for path in sorted(folder.iterdir()):
        if (not NAME.fullmatch(path.name) or not any(fnmatchcase(path.name, p) for p in patterns)
                or path.is_symlink() or not path.is_file()):
            continue
        try:
            models, unresolved, origin, target = inspect_launcher(path)
        except (OSError, UnicodeError):
            continue
        if models or unresolved or origin or target:
            entries[path.name] = {"models": models, "unresolved": sorted(unresolved),
                                  "origin": origin, "delegates_to": target,
                                  "availability": "not_probed"}
    # Resolve at most one observed hop: alias chains and cycles remain explicit.
    for row in entries.values():
        target = entries.get(row["delegates_to"])
        if target and not target["delegates_to"] and not (row["models"] or row["unresolved"] or row["origin"]):
            row.update(models=target["models"], unresolved=target["unresolved"], origin=target["origin"])
    return entries


def observations(path, models):
    """Count only recognized model IDs, from at most the last 1 MiB."""
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, 2) - 1024 * 1024))
        if stream.tell():
            stream.readline()  # Discard the partial first line.
        counts = Counter()
        for line in stream.read(1024 * 1024).decode("utf-8", "replace").splitlines():
            before, sep, after = line.partition(" -> ")
            if sep and before.split() and after.split():
                model, backend = before.split()[-1], after.split()[0]
                if model in models and re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", backend):
                    counts[model, backend] += 1
    return [{"model": m, "backend": b, "requests": n} for (m, b), n in counts.most_common()]


def settings_metadata(path):
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        return None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    result = {}
    ttl = data.get("subagentPromptCacheTtl")
    if isinstance(ttl, str) and re.fullmatch(r"[0-9]{1,4}[smh]", ttl):
        result["subagentPromptCacheTtl"] = ttl
    model_settings = data.get("modelSettings")
    if isinstance(model_settings, dict):
        result["modelSettingsIds"] = sorted(key for key in model_settings if IDENT.fullmatch(key))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local" / "bin")
    parser.add_argument("--launcher-glob", action="append", metavar="GLOB",
                        help="Basename glob (repeatable; replaces default globs)")
    parser.add_argument("--router-log", type=Path, help="Opt in to local aggregate route counts")
    parser.add_argument("--settings", type=Path, help="Opt in to cache TTL and model setting IDs")
    args = parser.parse_args()
    patterns = args.launcher_glob or DEFAULT_GLOBS
    if any(not p or "/" in p or "\\" in p for p in patterns):
        parser.error("--launcher-glob must match a basename, not a path")
    launchers = inventory(args.bin_dir, patterns)
    result = {"v": 1, "launchers": launchers}
    if args.router_log is not None:
        models = {m for row in launchers.values() for m in row["models"].values()}
        try:
            result["observed"] = observations(args.router_log, models)
        except OSError:
            result["observed"] = None
    if args.settings is not None:
        try:
            result["settings"] = settings_metadata(args.settings)
        except OSError:
            result["settings"] = None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
