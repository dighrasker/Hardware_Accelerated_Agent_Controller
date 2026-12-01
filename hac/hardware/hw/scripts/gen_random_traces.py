#!/usr/bin/env python3
"""
gen_random_traces.py -- generate test traces with Qwen3's real tokenizer.

Correctness set  (traces/random/rand_NNNN.{mem,json,expect})
  Each trace = some prose, optionally a <think> block, then 1-4 tool calls
  (sometimes separated by more prose), then <|im_end|>. Each call is drawn from:
    valid        random tool, ids 0..255, speed -32768..32767, both layouts,
                 both argument orders for the motor, edge values (0, 255, +-max)
    unknown_tool    name not one of the 3 tools
    missing_arg     a required argument left out
    extra_arg       an extra (known or unknown) argument added
    wrong_arg       e.g. read_temperature with camera_id
    out_of_range    id 256..999 / negative id / speed beyond int16
    not_integer     float, string or bool value
    bad_json        truncated / missing colon / missing brace / missing value
    missing_close   call cut off by <|im_end|> (or a new <tool_call>)
  The .json lists what was generated; the .expect is computed independently
  by expected_calls.py (the spec), never by this script.

Performance set  (traces/perf/)
  perf_calls_only.mem   200 valid calls back to back (worst case for HW:
                        every token is inside a call)
  perf_mixed.mem        realistic: prose + think blocks + 40 calls

Usage:
  python3 scripts/gen_random_traces.py --tokenizer TOK.json -n 300 --seed 1
"""
import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import expected_calls as ec   # noqa: E402

from tokenizers import Tokenizer  # noqa: E402

PROSE = [
    "Sure, I can help with that.",
    "Let me check the sensor reading for you.",
    "I'll capture an image from the camera now.",
    "Setting the motor speed as requested.",
    "The temperature sensor is connected over I2C.",
    "Here is what I found after looking at the robot's status.",
    "Okay, running the requested action.",
    "I need to read the temperature first, then adjust the motor.",
]
THINK = [
    "The user wants a reading. I should call read_temperature.",
    "Maybe I should use <tool_call> here, but first think about which sensor.",
    "The motor id is probably 2 and the speed should be lower.",
]
IDS = ["sensor_id", "camera_id", "motor_id"]


def rand_id(r):
    return r.choice([0, 1, 2, 3, 7, 12, 42, 99, 128, 254, 255, r.randint(0, 255)])


def rand_speed(r):
    return r.choice([0, 1, -1, 50, -75, 100, 1000, -1000, 32767, -32768,
                     r.randint(-32768, 32767)])


def valid_call(r):
    tool = r.choice(list(ec.TOOLS))
    _, req = ec.TOOLS[tool]
    args = {}
    for k in req:
        args[k] = rand_speed(r) if k == "speed" else rand_id(r)
    if tool == "set_motor_speed" and r.random() < 0.3:
        args = {"speed": args["speed"], "motor_id": args["motor_id"]}
    return {"name": tool, "arguments": args}


def dumps(obj, r):
    if r.random() < 0.75:
        return json.dumps(obj)                        # Qwen's own layout
    return json.dumps(obj, separators=(",", ":"))     # compact


def make_call(kind, r):
    """Return (text inside <tool_call>...</tool_call>, closes_normally)."""
    c = valid_call(r)
    if kind == "valid":
        pass
    elif kind == "unknown_tool":
        c["name"] = r.choice(["read_humidity", "unknown_tool", "set_motor", "capture",
                              "read_temperatures", "Read_Temperature", "rm_rf"])
    elif kind == "missing_arg":
        c["arguments"].pop(r.choice(list(c["arguments"])))
    elif kind == "extra_arg":
        k = r.choice(["speed", "camera_id", "sensor_id", "motor_id", "units", "timeout"])
        if k in c["arguments"]:
            k = "units"
        c["arguments"][k] = r.randint(0, 9)
    elif kind == "wrong_arg":
        c = {"name": "read_temperature", "arguments": {r.choice(["camera_id", "motor_id"]): 1}}
    elif kind == "out_of_range":
        k = r.choice(list(c["arguments"]))
        if k == "speed":
            c["arguments"][k] = r.choice([32768, -32769, 40000, 100000])
        else:
            c["arguments"][k] = r.choice([256, 300, 999, 1000, -1, -5])
    elif kind == "not_integer":
        k = r.choice(list(c["arguments"]))
        c["arguments"][k] = r.choice([1.5, "3", True, None, 2.0])
    text = dumps(c, r)
    if kind == "bad_json":
        i = text.index(":")
        text = r.choice([
            text[:-1],                                   # missing final }
            text.replace(":", "", 1),                    # missing colon
            text[: text.rindex(":") + 1] + "}}",         # missing value
            text.replace('"name"', "name", 1),           # unquoted key
            text[:i] + ': "read_temperature",, ' + text[i + 1:],
        ])
    closes = kind != "missing_close"
    return "\n" + text + "\n", closes, c


KINDS = (["valid"] * 12 + ["unknown_tool", "missing_arg", "extra_arg", "wrong_arg",
         "out_of_range", "not_integer", "bad_json", "missing_close"])


def write_trace(tk, path, text, meta):
    ids = tk.encode(text, add_special_tokens=False).ids
    with open(path + ".mem", "w") as f:
        f.write("".join(f"{i:05X}\n" for i in ids))
    with open(path + ".json", "w") as f:
        json.dump({"name": os.path.basename(path), "source": "gen_random_traces.py",
                   "generated_text": text, "token_count": len(ids),
                   "token_ids": ids, "generated_calls": meta}, f, indent=1)
    return ids


def random_trace(r):
    parts, meta = [], []
    parts.append(r.choice(PROSE))
    if r.random() < 0.3:
        parts.append("<think>\n" + r.choice(THINK) + "\n</think>\n")
    for i in range(r.randint(1, 4)):
        kind = r.choice(KINDS)
        body, closes, obj = make_call(kind, r)
        meta.append({"kind": kind, "call": obj})
        if closes:
            parts.append("<tool_call>" + body + "</tool_call>")
        elif r.random() < 0.5:
            parts.append("<tool_call>" + body + "<|im_end|>")
            break                                       # conversation ended
        else:
            parts.append("<tool_call>" + body)          # next <tool_call> cuts it off
            body2, _, obj2 = make_call("valid", r)
            meta.append({"kind": "valid", "call": obj2})
            parts.append("<tool_call>" + body2 + "</tool_call>")
        if r.random() < 0.4:
            parts.append("\n" + r.choice(PROSE) + "\n")
        else:
            parts.append("\n")
    text = "".join(parts)
    if not text.endswith("<|im_end|>"):
        text += "<|im_end|>"
    return text, meta


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("-n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()

    tk = Tokenizer.from_file(a.tokenizer)
    decode = lambda ids: tk.decode(ids, skip_special_tokens=False)   # noqa: E731
    r = random.Random(a.seed)

    rdir = os.path.join(root, "traces", "random")
    pdir = os.path.join(root, "traces", "perf")
    os.makedirs(rdir, exist_ok=True)
    os.makedirs(pdir, exist_ok=True)

    ncalls = 0
    for n in range(a.n):
        text, meta = random_trace(r)
        p = os.path.join(rdir, f"rand_{n:04d}")
        ids = write_trace(tk, p, text, meta)
        exp = ec.expected(ids, decode)
        ncalls += len(exp)
        with open(p + ".expect", "w") as f:
            f.write("".join(ec.fmt(e) + "\n" for e in exp))

    # ---- performance traces ----
    calls = "".join("<tool_call>" + make_call("valid", r)[0] + "</tool_call>\n"
                    for _ in range(200))
    ids = write_trace(tk, os.path.join(pdir, "perf_calls_only"), calls + "<|im_end|>", [])
    mixed = []
    for _ in range(40):
        mixed.append(" ".join(r.choice(PROSE) for _ in range(r.randint(2, 6))))
        if r.random() < 0.3:
            mixed.append("<think>\n" + " ".join(r.choice(THINK) for _ in range(3)) + "\n</think>\n")
        mixed.append("<tool_call>" + make_call("valid", r)[0] + "</tool_call>\n")
    ids2 = write_trace(tk, os.path.join(pdir, "perf_mixed"), "".join(mixed) + "<|im_end|>", [])
    for name, t in (("perf_calls_only", ids), ("perf_mixed", ids2)):
        exp = ec.expected(t, decode)
        with open(os.path.join(pdir, name + ".expect"), "w") as f:
            f.write("".join(ec.fmt(e) + "\n" for e in exp))

    print(f"random: {a.n} traces, {ncalls} calls -> {rdir}")
    print(f"perf:   perf_calls_only ({len(ids)} tokens), perf_mixed ({len(ids2)} tokens) -> {pdir}")


if __name__ == "__main__":
    main()
