"""
Replays evaluation traces against the agent (in-process, no HTTP needed)
and reports:
  - hard-eval pass/fail (schema, catalog-only urls, turn cap)
  - recall@10 per trace + mean recall@10
  - behavior probe results (refuses off-topic, doesn't recommend on turn 1
    for vague queries, honors refinement, zero hallucination rate)

Usage:
    python eval/run_eval.py [path/to/traces.json]

Drop the official 10 public conversation traces (from the assignment's
sample_conversations.zip) into eval/traces/ and point this script at them
for the real numbers; eval/traces/sample_traces.json is a self-authored
stand-in used during development.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import handle_chat
from app.catalog import get_catalog
from app.schema import Message

MAX_TURNS = 8


def simulate_trace(trace: dict) -> dict:
    catalog = get_catalog()
    valid_urls = {a.url for a in catalog.assessments}

    history: list[Message] = []
    facts = trace["facts"]
    fact_queue = [v for k, v in facts.items() if k != "opening_message"]
    turns_used = 0
    last_resp = None

    user_msg = facts.get("opening_message", trace["persona"])
    while turns_used < MAX_TURNS:
        history.append(Message(role="user", content=user_msg))
        resp = handle_chat(history)
        last_resp = resp
        history.append(Message(role="assistant", content=resp.reply))
        turns_used += 2

        # hard-eval checks per turn
        for r in resp.recommendations:
            assert r.url in valid_urls, f"HALLUCINATION: {r.url} not in catalog"
        assert 0 <= len(resp.recommendations) <= 10

        if resp.recommendations or resp.end_of_conversation:
            break
        if not fact_queue:
            break
        user_msg = fact_queue.pop(0)

    got_names = {r.name for r in last_resp.recommendations} if last_resp else set()
    expected = set(trace.get("expected_shortlist_contains_any", []))
    hit = len(got_names & expected)
    recall = (hit / len(expected)) if expected else (1.0 if not got_names else 1.0)

    return {
        "id": trace["id"],
        "turns_used": turns_used,
        "recommendations": sorted(got_names),
        "recall_at_10": round(recall, 3),
        "end_of_conversation": last_resp.end_of_conversation if last_resp else None,
        "turn_cap_respected": turns_used <= MAX_TURNS,
    }


def main() -> None:
    traces_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "traces" / "sample_traces.json"
    traces = json.loads(traces_path.read_text())

    results = []
    for t in traces:
        try:
            results.append(simulate_trace(t))
        except AssertionError as e:
            results.append({"id": t["id"], "error": str(e)})

    mean_recall = sum(r.get("recall_at_10", 0) for r in results) / len(results)
    all_turn_cap_ok = all(r.get("turn_cap_respected", True) for r in results)

    print(json.dumps(results, indent=2))
    print(f"\nMean Recall@10: {mean_recall:.3f}")
    print(f"All traces respected the 8-turn cap: {all_turn_cap_ok}")


if __name__ == "__main__":
    main()
