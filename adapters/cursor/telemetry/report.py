#!/usr/bin/env python3
"""Measurement report for the 2.12.0 observe-only probe.

Turns the NDJSON metric stream into the numbers the 2.12 gate needs: who spends
context, how much, how often, and how much of it survives to be re-sent turn
after turn.

Two accounting rules matter for reading the output:

1. Each logical tool call is counted once. `postToolUse` is the canonical cost
   record because it fires for every tool; `afterMCPExecution` is used fo
   server attribution, and only counted as cost when it has no matching
   `postToolUse` (which is how we detect a host that does not route MCP calls
   through the generic hook).
2. Context impact is split into *observed* and *derived*. Observed comes from
   `preCompact` and is ground truth. Derived is a share of measured tool bytes,
   which is not the whole window: system prompt, rules, reasoning and assistant
   output are not observable through hooks.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _bootstrap() -> None:
    scripts_dir = Path(__file__).resolve().parents[1]


_bootstrap()

from adapters.cursor.telemetry import store, taxonomy  # noqa: E402

GATE_MIN_EXTERNAL_KB_PER_SESSION = 30.0
GATE_MIN_COMPACTIONS_PER_SESSION = 1.0

# Duration tolerance when joining postToolUse to afterMCPExecution.
_DURATION_TOLERANCE_MS = 50


# --- loading -----------------------------------------------------------------


def load_records(directory: Path, scope: str | None = None) -> list[dict]:
    records: list[dict] = []
    if not directory.is_dir():
        return records
    for path in sorted(directory.glob("probe-*.ndjson")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                records.append(record)
    if scope:
        records = [r for r in records if r.get("scope") == scope]
    return records


# --- correlation -------------------------------------------------------------


def _join_key(record: dict) -> tuple:
    return (
        record.get("conversation_id"),
        record.get("generation_id"),
        record.get("tool_name"),
    )


def correlate(records: list[dict]) -> tuple[list[dict], dict]:
    """Attribute MCP calls and pick the canonical cost record for each call.

    Returns the canonical cost records plus calibration counters describing how
    well the join worked — the thing to look at before trusting any class split.
    """
    post = [r for r in records if r.get("hook_event") == "postToolUse"]
    mcp = [r for r in records if r.get("hook_event") == "afterMCPExecution"]

    buckets: dict[tuple, list[dict]] = {}
    for record in mcp:
        buckets.setdefault(_join_key(record), []).append(record)

    matched_mcp: set[int] = set()
    resolved = 0
    unresolved = 0

    for record in post:
        if not record.get("needs_correlation"):
            continue
        candidates = buckets.get(_join_key(record), [])
        hit = None
        for candidate in candidates:
            if id(candidate) in matched_mcp:
                continue
            left = record.get("duration_ms")
            right = candidate.get("duration_ms")
            if isinstance(left, int) and isinstance(right, int):
                if abs(left - right) > _DURATION_TOLERANCE_MS:
                    continue
            hit = candidate
            break
        if hit is None:
            unresolved += 1
            continue
        matched_mcp.add(id(hit))
        record["tool_class"] = hit.get("tool_class", record.get("tool_class"))
        record["class_source"] = "correlated_mcp_server_name"
        record["mcp_server_name"] = hit.get("mcp_server_name")
        resolved += 1

    # An MCP record with no postToolUse partner is itself a cost record: the
    # host did not route that call through the generic hook.
    orphans = [r for r in mcp if id(r) not in matched_mcp]
    # Orphans whose tool also appears in post (non-correlating tool) are still
    # counted once, via the orphan, only when no post record shares the key.
    post_keys = {_join_key(r) for r in post}
    orphan_costs = [r for r in orphans if _join_key(r) not in post_keys]

    calibration = {
        "post_tool_use_records": len(post),
        "after_mcp_records": len(mcp),
        "needed_correlation": resolved + unresolved,
        "correlation_resolved": resolved,
        "correlation_unresolved": unresolved,
        "mcp_orphans_counted_as_cost": len(orphan_costs),
        "mcp_orphans_total": len(orphans),
    }
    return post + orphan_costs, calibration


# --- amplification -----------------------------------------------------------


def _generation_timeline(records: list[dict]) -> dict[str, list[float]]:
    """First-seen timestamp of every generation, per conversation."""
    seen: dict[str, dict[str, float]] = {}
    for record in records:
        conversation = record.get("conversation_id")
        generation = record.get("generation_id")
        ts = record.get("ts")
        if not isinstance(conversation, str) or not isinstance(generation, str):
            continue
        if not isinstance(ts, (int, float)):
            continue
        bucket = seen.setdefault(conversation, {})
        if generation not in bucket or ts < bucket[generation]:
            bucket[generation] = float(ts)
    return {conv: sorted(gens.values()) for conv, gens in seen.items()}


def _compaction_times(records: list[dict]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for record in records:
        if record.get("kind") != "compact":
            continue
        conversation = record.get("conversation_id")
        ts = record.get("ts")
        if isinstance(conversation, str) and isinstance(ts, (int, float)):
            out.setdefault(conversation, []).append(float(ts))
    return {conv: sorted(values) for conv, values in out.items()}


def amplified_cost(record: dict, timeline: dict[str, list[float]], compactions: dict[str, list[float]]) -> int:
    """`output_bytes` multiplied by the turns that still had to carry it."""
    size = record.get("output_bytes")
    if not isinstance(size, int):
        return 0
    conversation = record.get("conversation_id")
    ts = record.get("ts")
    if not isinstance(conversation, str) or not isinstance(ts, (int, float)):
        return size
    horizon = float("inf")
    for compact_ts in compactions.get(conversation, []):
        if compact_ts > ts:
            horizon = compact_ts
            break
    turns = sum(1 for gen_ts in timeline.get(conversation, []) if ts < gen_ts < horizon)
    return size * (1 + turns)


# --- aggregation -------------------------------------------------------------


def _percentile(values: list[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = int(round((pct / 100.0) * (len(ordered) - 1)))
    return ordered[max(0, min(index, len(ordered) - 1))]


def aggregate(records: list[dict]) -> dict:
    costs, calibration = correlate(records)
    timeline = _generation_timeline(records)
    compactions = _compaction_times(records)

    per_class: dict[str, dict] = {}
    for record in costs:
        klass = record.get("tool_class") or taxonomy.BUILTIN_OTHER
        bucket = per_class.setdefault(
            klass,
            {"calls": 0, "output_bytes": 0, "input_bytes": 0, "amplified_bytes": 0,
             "sizes": [], "durations": [], "tools": {}},
        )
        bucket["calls"] += 1
        size = record.get("output_bytes") if isinstance(record.get("output_bytes"), int) else 0
        in_size = record.get("input_bytes") if isinstance(record.get("input_bytes"), int) else 0
        bucket["output_bytes"] += size
        bucket["input_bytes"] += in_size
        bucket["sizes"].append(size)
        bucket["amplified_bytes"] += amplified_cost(record, timeline, compactions)
        duration = record.get("duration_ms")
        if isinstance(duration, int):
            bucket["durations"].append(duration)
        tool = record.get("tool_name")
        if isinstance(tool, str):
            bucket["tools"][tool] = bucket["tools"].get(tool, 0) + 1

    total_bytes = sum(b["output_bytes"] for b in per_class.values()) or 0
    total_amplified = sum(b["amplified_bytes"] for b in per_class.values()) or 0

    classes = []
    for klass, bucket in per_class.items():
        classes.append(
            {
                "class": klass,
                "calls": bucket["calls"],
                "output_kb": bucket["output_bytes"] / 1024.0,
                "input_kb": bucket["input_bytes"] / 1024.0,
                "p50_bytes": _percentile(bucket["sizes"], 50),
                "p95_bytes": _percentile(bucket["sizes"], 95),
                "max_bytes": max(bucket["sizes"]) if bucket["sizes"] else 0,
                "duration_p95_ms": _percentile(bucket["durations"], 95),
                "share_pct": (bucket["output_bytes"] / total_bytes * 100.0) if total_bytes else 0.0,
                "amplified_kb": bucket["amplified_bytes"] / 1024.0,
                "amplified_share_pct": (bucket["amplified_bytes"] / total_amplified * 100.0) if total_amplified else 0.0,
                "top_tools": sorted(bucket["tools"].items(), key=lambda kv: -kv[1])[:5],
            }
        )
    classes.sort(key=lambda item: -item["amplified_kb"])

    sessions = {r.get("conversation_id") for r in costs if isinstance(r.get("conversation_id"), str)}
    session_count = len(sessions) or 0

    compaction_records = [r for r in records if r.get("kind") == "compact"]
    observed = [
        {
            "conversation_id": r.get("conversation_id"),
            "trigger": r.get("trigger"),
            "context_tokens": r.get("context_tokens"),
            "context_window_size": r.get("context_window_size"),
            "context_usage_percent": r.get("context_usage_percent"),
            "message_count": r.get("message_count"),
            "messages_to_compact": r.get("messages_to_compact"),
            "is_first_compaction": r.get("is_first_compaction"),
        }
        for r in compaction_records
    ]

    # Derived bytes-per-token ratio, calibrated on the first compaction of each
    # conversation: tool bytes seen before it vs tokens actually in the window.
    ratios = []
    for conversation in sessions:
        firsts = [
            r for r in compaction_records
            if r.get("conversation_id") == conversation and isinstance(r.get("context_tokens"), int)
        ]
        if not firsts:
            continue
        first = min(firsts, key=lambda r: r.get("ts", 0))
        cutoff = first.get("ts", 0)
        seen_bytes = sum(
            r.get("output_bytes", 0)
            for r in costs
            if r.get("conversation_id") == conversation
            and isinstance(r.get("output_bytes"), int)
            and isinstance(r.get("ts"), (int, float))
            and r["ts"] <= cutoff
        )
        tokens = first.get("context_tokens") or 0
        if tokens:
            ratios.append(seen_bytes / tokens)

    external_bytes = per_class.get(taxonomy.MCP_EXTERNAL, {}).get("output_bytes", 0)
    external_kb_per_session = (external_bytes / 1024.0 / session_count) if session_count else 0.0
    compactions_per_session = (len(compaction_records) / session_count) if session_count else 0.0

    gate = {
        "sessions": session_count,
        "mcp_external_kb_per_session": external_kb_per_session,
        "compactions_per_session": compactions_per_session,
        "threshold_kb": GATE_MIN_EXTERNAL_KB_PER_SESSION,
        "threshold_compactions": GATE_MIN_COMPACTIONS_PER_SESSION,
        "artifacts_v1_justified": (
            external_kb_per_session >= GATE_MIN_EXTERNAL_KB_PER_SESSION
            and compactions_per_session >= GATE_MIN_COMPACTIONS_PER_SESSION
        ),
    }

    return {
        "events_total": len(records),
        "cost_records": len(costs),
        "sessions": session_count,
        "total_output_kb": total_bytes / 1024.0,
        "total_amplified_kb": total_amplified / 1024.0,
        "classes": classes,
        "compactions": observed,
        "derived_bytes_per_token": (sum(ratios) / len(ratios)) if ratios else None,
        "calibration": calibration,
        "gate": gate,
    }


# --- rendering ---------------------------------------------------------------


def render(summary: dict) -> str:
    lines: list[str] = []
    lines.append("=== HARNESS 2.12.0 — measurement report (observe-only) ===")
    lines.append(
        f"events={summary['events_total']}  cost_records={summary['cost_records']}  "
        f"sessions={summary['sessions']}  tool_output={summary['total_output_kb']:.1f} KB  "
        f"re-sent cost={summary['total_amplified_kb']:.1f} KB"
    )
    lines.append("")

    lines.append("--- cost by class (one row per class; amplified = bytes x turns still carrying them) ---")
    header = (
        f"{'class':<20} {'calls':>5} {'out_KB':>8} {'p50_B':>7} {'p95_B':>8} {'max_B':>9} "
        f"{'in_KB':>7} {'dur_p95':>8} {'share%':>7} {'ampl_KB':>9} {'ampl%':>7}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for row in summary["classes"]:
        lines.append(
            f"{row['class']:<20} {row['calls']:>5} {row['output_kb']:>8.1f} {row['p50_bytes']:>7} "
            f"{row['p95_bytes']:>8} {row['max_bytes']:>9} {row['input_kb']:>7.1f} "
            f"{row['duration_p95_ms']:>8} {row['share_pct']:>7.1f} {row['amplified_kb']:>9.1f} "
            f"{row['amplified_share_pct']:>7.1f}"
        )
    if not summary["classes"]:
        lines.append("(no cost records yet)")
    lines.append("")

    lines.append("--- top tools per class ---")
    for row in summary["classes"]:
        if not row["top_tools"]:
            continue
        tools = ", ".join(f"{name} x{count}" for name, count in row["top_tools"])
        lines.append(f"{row['class']:<20} {tools}")
    lines.append("")

    lines.append("--- context impact ---")
    lines.append("observed (ground truth, from preCompact):")
    if summary["compactions"]:
        for item in summary["compactions"]:
            lines.append(
                f"  trigger={item['trigger']} usage={item['context_usage_percent']}% "
                f"tokens={item['context_tokens']}/{item['context_window_size']} "
                f"messages={item['message_count']} to_compact={item['messages_to_compact']} "
                f"first={item['is_first_compaction']}"
            )
    else:
        lines.append("  no compaction observed yet — context occupancy is not measurable without it")
    ratio = summary["derived_bytes_per_token"]
    lines.append(
        f"derived: {ratio:.1f} tool-output bytes per context token (calibrated on first compaction)"
        if ratio
        else "derived: not computable yet (needs at least one compaction in a measured session)"
    )
    lines.append(
        "  note: class shares above are shares of measured TOOL bytes, not of the whole window. "
        "System prompt, rules, reasoning and assistant output are not observable via hooks."
    )
    lines.append("")

    cal = summary["calibration"]
    lines.append("--- calibration (read this before trusting the class split) ---")
    lines.append(
        f"postToolUse={cal['post_tool_use_records']}  afterMCPExecution={cal['after_mcp_records']}  "
        f"needed_correlation={cal['needed_correlation']}  resolved={cal['correlation_resolved']}  "
        f"unresolved={cal['correlation_unresolved']}"
    )
    lines.append(
        f"mcp_orphans={cal['mcp_orphans_total']} (counted as cost: {cal['mcp_orphans_counted_as_cost']})"
    )
    unattributed = next(
        (row["calls"] for row in summary["classes"] if row["class"] == taxonomy.MCP_UNATTRIBUTED), 0
    )
    other = next((row["calls"] for row in summary["classes"] if row["class"] == taxonomy.BUILTIN_OTHER), 0)
    lines.append(f"canary classes: mcp_unattributed={unattributed}  builtin_other={other}")
    lines.append("")

    gate = summary["gate"]
    lines.append("--- 2.12 gate ---")
    lines.append(
        f"mcp_external: {gate['mcp_external_kb_per_session']:.1f} KB/session "
        f"(threshold {gate['threshold_kb']:.0f})"
    )
    lines.append(
        f"compactions:  {gate['compactions_per_session']:.2f} /session "
        f"(threshold {gate['threshold_compactions']:.0f})"
    )
    lines.append(
        "artifacts.v1 justified: "
        + ("YES" if gate["artifacts_v1_justified"] else "NO — not enough external MCP cost yet")
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="2.12.0 probe measurement report")
    parser.add_argument("--dir", default=None, help="probe NDJSON directory")
    parser.add_argument("--scope", default=None, choices=["client", "local", "unknown"])
    parser.add_argument("--json", action="store_true", help="emit raw JSON summary")
    args = parser.parse_args(argv)

    directory = Path(args.dir) if args.dir else store.sessions_dir()
    records = load_records(directory, args.scope)
    summary = aggregate(records)
    summary["source_dir"] = str(directory)
    summary["scope_filter"] = args.scope

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
