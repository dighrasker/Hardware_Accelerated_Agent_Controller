#!/usr/bin/env python3
"""Build 20 controlled HAC traces from existing Qwen3-0.6B output.

Run from hac/ after generating the original traces:
    python3 generate_extended_traces.py --input traces --output traces_extended

Requires: transformers (only the tokenizer is loaded; no model inference).
"""
import argparse
import csv
import json
from pathlib import Path

from transformers import AutoTokenizer

MODEL = "Qwen/Qwen3-0.6B"
VALID_TOOLS = {
    "read_temperature": {"sensor_id"},
    "capture_image": {"camera_id"},
    "set_motor_speed": {"motor_id", "speed"},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, default=Path("traces"))
    ap.add_argument("--output", type=Path, default=Path("traces_extended"))
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(MODEL)
    special = {s: tokenizer.convert_tokens_to_ids(s) for s in (
        "<tool_call>", "</tool_call>", "<think>", "</think>", "<|im_end|>"
    )}
    if special != {
        "<tool_call>": 151657, "</tool_call>": 151658,
        "<think>": 151667, "</think>": 151668, "<|im_end|>": 151645,
    }:
        raise RuntimeError(f"Unexpected Qwen token IDs: {special}")
    TS, TE, KS, KE, EOS = [special[s] for s in (
        "<tool_call>", "</tool_call>", "<think>", "</think>", "<|im_end|>"
    )]

    def seed(name):
        p = args.input / f"{name}.json"
        if not p.exists():
            raise FileNotFoundError(f"Missing {p}. Run your original generate_traces.py first.")
        obj = json.loads(p.read_text())
        return obj["token_ids"]

    def call(name):
        ids = seed(name)
        a, b = ids.index(TS), ids.index(TE)
        return ids[a:b + 1]  # excludes Qwen <|im_end|> and other wrappers

    # Reuse real Qwen-generated calls as atomic units. Each call is a
    # complete <tool_call> ... </tool_call> token sequence.
    calls = [call(n) for n in (
        "single_temperature", "single_camera", "single_motor",
        "temperature_alt", "motor_alt",
    )]

    # Ordinary Qwen-generated prose, not a tool call. Repetition makes the
    # long traces controlled stress tests, not independent natural conversations.
    prose = [x for x in seed("no_tool_call") if x != EOS]
    if any(x in (TS, TE, KS, KE) for x in prose):
        raise ValueError("The no_tool_call seed contains tool or think delimiters")
    newline = tokenizer.encode("\n", add_special_tokens=False)
    prose = prose + newline

    def filler(n):
        if n <= 0:
            return []
        return (prose * ((n // len(prose)) + 1))[:n]

    def payload(text):
        return [TS] + tokenizer.encode(text, add_special_tokens=False) + [TE]

    def invalid_json():
        return payload('{"name":"read_temperature","arguments":{"sensor_id":}}')

    def unknown_tool():
        return payload('{"name":"unknown_tool","arguments":{"sensor_id":0}}')

    def missing_argument():
        return payload('{"name":"set_motor_speed","arguments":{"motor_id":0}}')

    def valid_calls(n):
        return [calls[i % len(calls)] for i in range(n)]

    def flatten(parts):
        return [x for part in parts for x in part]

    def back_to_back(n):
        return flatten(valid_calls(n))

    def spaced(n, gap=50):
        return flatten([piece for i, c in enumerate(valid_calls(n))
                        for piece in ((filler(gap) if i else []), c)])

    def density(n, total=5000):
        selected = valid_calls(n)
        count = sum(len(x) for x in selected)
        if count > total:
            raise ValueError(f"{n} calls require {count} tokens, over budget {total}")
        # Distribute ordinary tokens across n+1 gaps. Exact total length.
        remaining = total - count
        gaps = [remaining // (n + 1)] * (n + 1)
        for i in range(remaining % (n + 1)):
            gaps[i] += 1
        return flatten([piece for i in range(n + 1)
                        for piece in ([filler(gaps[i])] + ([selected[i]] if i < n else []))])

    # Independent reference oracle, NOT the C++ detector under test.
    # Policy: think start aborts partial call; nested starts restart capture;
    # unmatched think end is ignored; incomplete calls at EOF are dropped.
    def expected_dispatches(ids):
        thinking = False
        capturing = False
        buf = []
        results = []
        for token in ids:
            if token == KS:
                thinking, capturing, buf = True, False, []
                continue
            if token == KE:
                thinking = False
                continue
            if thinking:
                continue
            if token == TS:
                capturing, buf = True, []
            elif token == TE and capturing:
                capturing = False
                try:
                    obj = json.loads(tokenizer.decode(buf, skip_special_tokens=False))
                    name = obj.get("name")
                    a = obj.get("arguments")
                    if (name in VALID_TOOLS and isinstance(a, dict)
                            and set(a) == VALID_TOOLS[name]
                            and all(type(v) is int for v in a.values())):
                        results.append(obj)
                except (json.JSONDecodeError, AttributeError, TypeError):
                    pass
                buf = []
            elif capturing:
                buf.append(token)
        return results

    cases = []

    def add(name, category, ids, expected_count, description):
        actual = expected_dispatches(ids)
        if len(actual) != expected_count:
            raise AssertionError(f"{name}: expected {expected_count}, oracle got {len(actual)}")
        cases.append((name, category, ids, actual, description))

    # Category A: 8 traces
    add("a_back_to_back_2", "A", back_to_back(2), 2, "2 adjacent calls")
    add("a_back_to_back_10", "A", back_to_back(10), 10, "10 adjacent calls")
    add("a_back_to_back_50", "A", back_to_back(50), 50, "50 adjacent calls")
    add("a_spaced_10", "A", spaced(10), 10, "10 calls, 50 ordinary tokens between")
    add("a_spaced_50", "A", spaced(50), 50, "50 calls, 50 ordinary tokens between")
    for n in (5, 25, 50):
        add(f"a_density_{n}", "A", density(n), n,
            f"{n} calls among exactly 5000 tokens")

    # Category B: 6 traces. Thinking content uses Qwen-generated prose as
    # controlled filler; these are SYNTHETIC think blocks, not natural chain of thought.
    add("b_think_short", "B", [KS] + filler(100) + [KE] + calls[0], 1,
        "100-token synthetic thinking section, then real call")
    add("b_think_long", "B", [KS] + filler(1000) + [KE] + calls[1], 1,
        "1000-token synthetic thinking section, then real call")
    add("b_fake_call_inside_think", "B", [KS] + filler(25) + calls[0] + [KE], 0,
        "Valid-looking call inside think block must be ignored")
    add("b_think_then_real_call", "B", [KS] + calls[0] + [KE] + calls[1], 1,
        "Fake call in thinking followed by one real call")
    add("b_multiple_think_blocks", "B",
        [KS] + filler(150) + calls[0] + [KE] + calls[1]
        + [KS] + filler(150) + calls[2] + [KE] + calls[3]
        + [KS] + filler(150) + [KE] + calls[4], 3,
        "Three think blocks, two fake calls, three real calls")
    add("b_unclosed_think", "B", [KS] + filler(50) + calls[0], 0,
        "Unclosed thinking section suppresses later call")

    # Category D: 6 traces
    add("d_valid_invalid_valid", "D", calls[0] + invalid_json() + calls[1], 2,
        "Valid / invalid JSON / valid")
    add("d_missing_close_recovery", "D", calls[0][:-1] + calls[1], 1,
        "Unclosed call interrupted by new opening delimiter")
    add("d_unknown_tool_recovery", "D", unknown_tool() + calls[0], 1,
        "Unknown tool followed by valid call")
    add("d_missing_argument_recovery", "D", missing_argument() + calls[2], 1,
        "Missing argument followed by valid call")
    bad = [invalid_json(), unknown_tool(), missing_argument(),
           invalid_json(), unknown_tool()]
    add("d_multiple_invalid", "D", flatten(bad) + calls[0], 1,
        "Five invalid calls followed by valid call")
    mixed = flatten([piece for i in range(10)
                     for piece in (calls[i % len(calls)], bad[i % len(bad)])])
    add("d_mixed_stress", "D", mixed, 10,
        "Ten valid calls alternating with ten invalid calls")

    assert len(cases) == 20
    summary = []
    for name, category, ids, expected, description in cases:
        text = tokenizer.decode(ids, skip_special_tokens=False)
        tokens = [{
            "index": i, "id": token,
            "hex": f"{token:05X}",
            "token": tokenizer.convert_ids_to_tokens(token),
            "decoded": tokenizer.decode([token], skip_special_tokens=False),
        } for i, token in enumerate(ids)]
        obj = {
            "name": name,
            "source": "constructed_from_qwen3_0.6b_traces",
            "model": MODEL,
            "prompt": description,
            "generated_text": text,
            "token_count": len(ids),
            "token_ids": ids,
            "tokens": tokens,
            "expected_dispatch_count": len(expected),
            "expected_tool_calls": expected,
            "description": description,
            "synthetic": True,
        }
        (args.output / f"{name}.json").write_text(json.dumps(obj, indent=2))
        mem_path = args.output / f"{name}.mem"
        mem_path.write_text("".join(f"{x:05X}\n" for x in ids))
        reread = [int(s, 16) for s in mem_path.read_text().splitlines()]
        assert reread == ids
        summary.append({"name": name, "category": category,
                        "tokens": len(ids), "expected_dispatches": len(expected),
                        "description": description})
        print(f"{name:30} {len(ids):6} tokens  {len(expected):3} dispatches")

    with (args.output / "manifest.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=summary[0].keys())
        writer.writeheader()
        writer.writerows(summary)
    print(f"\nSaved {len(cases)} JSON/MEM pairs and manifest.csv in {args.output}")
    print("NOTE: These are controlled stress traces assembled from Qwen outputs.")
    print("Also benchmark untouched model-generated outputs for ecological validity.")


if __name__ == "__main__":
    main()
