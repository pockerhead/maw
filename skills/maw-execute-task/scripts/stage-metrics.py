#!/usr/bin/env python3
"""Extract accounting data from one MAW attempt. Never emit transcript content."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path


def count(mapping, key):
    n = mapping.get(key) if isinstance(mapping, dict) else None
    return n if type(n) is int and n >= 0 else None


def add(*values):
    return None if None in values else sum(values)


def timestamp(value):
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if dt.tzinfo is not None:
                return dt
        except ValueError:
            pass
    return None


def events(path, previous):
    with open(path, 'rb') as current:
        if previous:
            with open(previous, 'rb') as prior:
                for line in prior:
                    if not line.endswith(b'\n') or line != current.readline():
                        raise ValueError('not an append-only continuation')
        for line in current:
            if line.strip():
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError('not an event')
                yield event


def claude_tokens(usage):
    write = count(usage, 'cache_creation_input_tokens')
    fresh = add(count(usage, 'input_tokens'), write)
    read = count(usage, 'cache_read_input_tokens')
    return fresh, read, write, add(fresh, read), count(usage, 'output_tokens')


def claude(rows, native):
    messages = {}
    tools = set()
    tools_known = True
    first = last = result = None
    seen = False
    for e in rows:
        if e.get('parent_tool_use_id'):
            continue
        dt = timestamp(e.get('timestamp')) if native else None
        if dt is not None:
            first = min(first, dt) if first else dt
            last = max(last, dt) if last else dt
        if not native and e.get('type') == 'result':
            if result is not None:
                raise ValueError('expected one attempt')
            result = e
            seen = True
        if e.get('type') != 'assistant':
            continue
        msg = e.get('message')
        if not isinstance(msg, dict) or msg.get('model') == '<synthetic>':
            continue
        seen = True
        mid = msg.get('id')
        # The persisted transcript splits one response into several content blocks.
        # Keep only numeric snapshots, never message text, arguments, or tool results.
        messages[mid] = claude_tokens(msg.get('usage'))
        blocks = msg.get('content')
        if not isinstance(blocks, list):
            tools_known = False
            continue
        for block in blocks:
            if isinstance(block, dict) and block.get('type') == 'tool_use':
                if block.get('name') == 'SubagentHandback':  # harness terminal delivery, not worker tool use
                    continue
                if isinstance(block.get('id'), str) and block['id']:
                    tools.add(block['id'])
                else:
                    tools_known = False
    if not seen:
        raise ValueError('no Claude events')
    tokens = (None,) * 5
    if messages and all(isinstance(k, str) and k for k in messages):
        tokens = tuple(add(*col) for col in zip(*messages.values()))
    if not native:
        result_tokens = claude_tokens(result.get('usage')) if result is not None else (None,) * 5
        crash_reset = (result is not None and result.get('subtype') == 'error_during_execution'
                       and any(v for v in tokens[:4]) and not any(result_tokens))
        if result is not None and isinstance(result.get('usage'), dict) and not crash_reset:
            tokens = result_tokens
        else:
            # Live assistant frames can carry placeholder output counts.
            tokens = (*tokens[:4], None)
    duration = count(result, 'duration_ms')
    source = 'result' if duration is not None else None
    if duration is None and first is not None and last > first:
        duration = round((last - first).total_seconds() * 1000)
        source = 'event_span'
    # A wrapper emitting only the result exposes no evidence about tool calls.
    return tokens, len(tools) if tools_known and messages else None, duration, source


def codex(rows):
    tools = set()
    tools_known = True
    seen = False
    usage = None
    turns = terminals = 0
    has_items = False
    for e in rows:
        kind = e.get('type')
        if kind in ('turn.started', 'thread.started', 'turn.completed', 'turn.failed'):
            seen = True
        if kind == 'turn.started':
            turns += 1
        elif kind in ('turn.completed', 'turn.failed'):
            terminals += 1
            usage = e.get('usage') if kind == 'turn.completed' else None
        elif kind in ('item.started', 'item.updated', 'item.completed'):
            has_items = True
            seen = True
            item = e.get('item') or {}
            ty = item.get('type')
            if ty in ('command_execution', 'mcp_tool_call', 'web_search', 'file_change', 'collab_tool_call'):
                if isinstance(item.get('id'), str) and item['id']:
                    tools.add(item['id'])
                else:
                    tools_known = False
            elif ty not in ('agent_message', 'reasoning', 'todo_list', 'error'):
                tools_known = False
    if not seen or turns > 1 or terminals > 1:
        raise ValueError('expected one fresh Codex attempt')
    total = count(usage, 'input_tokens')
    read = count(usage, 'cached_input_tokens')
    if total is not None and read is not None and read > total:
        read = None
    fresh = total - read if total is not None and read is not None else None
    tokens = fresh, read, count(usage, 'cache_write_input_tokens'), total, count(usage, 'output_tokens')
    return tokens, len(tools) if tools_known and has_items else None, None, None


def runner_duration(capture):
    clock = Path(capture).parent / 'runner'
    try:
        start, end = (timestamp((clock / name).read_text(encoding='ascii').strip())
                      for name in ('started', 'finished'))
    except (OSError, UnicodeError):
        return None
    if start and end and end >= start:
        return round((end - start).total_seconds() * 1000)
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('format', choices=('claude-native', 'claude-stream', 'codex-exec'))
    p.add_argument('transcript')
    p.add_argument('--previous', help='exact pre-continuation native archive (verify and skip prefix)')
    p.add_argument('--runner-clock', action='store_true', help='use sibling runner/started and runner/finished')
    p.add_argument('--duration-ms', type=int, help='measured wall time for this attempt only')
    args = p.parse_args()
    if args.previous and args.format != 'claude-native' or args.duration_ms is not None and args.duration_ms < 0:
        p.error('invalid attempt boundary or duration')
    rows = events(args.transcript, args.previous)
    try:
        if args.format == 'codex-exec':
            tokens, calls, duration, source = codex(rows)
        else:
            tokens, calls, duration, source = claude(rows, args.format == 'claude-native')
    except (OSError, ValueError, TypeError, RecursionError, AttributeError):
        sys.exit('stage metrics unavailable: unreadable, malformed or ambiguous attempt')
    if args.runner_clock:
        elapsed = runner_duration(args.transcript)
        if elapsed is not None:
            duration, source = elapsed, 'runner'
    if args.duration_ms is not None:
        duration, source = args.duration_ms, 'wall'
    fresh, read, write, total, out = tokens
    print(json.dumps(dict(fresh_input_tokens=fresh, cache_read_tokens=read, cache_write_tokens=write,
                          input_tokens=total, output_tokens=out, total_tokens=add(total, out),
                          tool_calls=calls, duration_ms=duration, duration_source=source)))


if __name__ == '__main__':
    main()
