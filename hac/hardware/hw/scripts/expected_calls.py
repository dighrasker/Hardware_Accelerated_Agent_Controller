#!/usr/bin/env python3
"""
expected_calls.py -- the reference ("golden") answer for every tool call in a trace.

This is the SPEC that both the RTL (tb_hac.sv) and the C++ baseline are graded
against for the parser-correctness metric. It does not look at either
implementation: it decodes the tokens with Qwen3's full vocabulary and applies
the tool schema.

A call is DISPATCHED only if all of these hold:
  * it is opened by <tool_call> (outside any <think> block) and closed by
    </tool_call>  (EOS or a new <tool_call> first = aborted -> dropped)
  * the text between them is valid JSON: an object with exactly the keys
    "name" and "arguments"
  * name is read_temperature / capture_image / set_motor_speed
  * arguments has EXACTLY that tool's keys (no missing, no extra)
  * every value is a JSON integer (not float / string / bool);
    ids 0..255, speed -32768..32767
Otherwise the call is DROPPED (with a reason, for the report).

Output (.expect), one line per call in order:
    D <opcode> <device_id> <value>      opcode 1=read_temp 2=capture 3=motor
    X <reason>
"""
import argparse
import json
import sys

TOK_ENDOFTEXT, TOK_IM_END = 151643, 151645
TOK_TOOL_START, TOK_TOOL_END = 151657, 151658
TOK_THINK_START, TOK_THINK_END = 151667, 151668

TOOLS = {   # name -> (opcode, required args in canonical order)
    "read_temperature": (1, ["sensor_id"]),
    "capture_image":    (2, ["camera_id"]),
    "set_motor_speed":  (3, ["motor_id", "speed"]),
}
RANGE = {"sensor_id": (0, 255), "camera_id": (0, 255), "motor_id": (0, 255),
         "speed": (-32768, 32767)}


def split_calls(tokens):
    """Yield (closed_ok, [token ids inside the call], index of its <tool_call>)
    per call, in order. Same gatekeeping rules as the hardware frontend."""
    in_call = in_think = False
    body, start = [], -1
    for i, t in enumerate(tokens):
        if in_think:
            if t in (TOK_THINK_END, TOK_IM_END, TOK_ENDOFTEXT):
                in_think = False
            continue
        if t == TOK_TOOL_START:
            if in_call:
                yield False, body, start
            in_call, body, start = True, [], i
        elif in_call:
            if t == TOK_TOOL_END:
                yield True, body, start
                in_call = False
            elif t in (TOK_IM_END, TOK_ENDOFTEXT):
                yield False, body, start
                in_call = False
            else:
                body.append(t)
        elif t == TOK_THINK_START:
            in_think = True
    # a call still open at end of trace never completes: no outcome


def judge(text):
    """Apply the tool schema. Returns ('D', op, id, val) or ('X', reason)."""
    def no_dupes(pairs):
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate key")
        return dict(pairs)
    try:
        obj = json.loads(text, object_pairs_hook=no_dupes)
    except ValueError:
        return ("X", "bad_json")
    if not isinstance(obj, dict) or set(obj) != {"name", "arguments"}:
        return ("X", "bad_structure")
    name, args = obj["name"], obj["arguments"]
    if not isinstance(name, str) or name not in TOOLS:
        return ("X", "unknown_tool")
    if not isinstance(args, dict):
        return ("X", "bad_structure")
    op, req = TOOLS[name]
    if set(args) - set(req):
        return ("X", "extra_arg")
    if set(req) - set(args):
        return ("X", "missing_arg")
    for k in req:
        v = args[k]
        if not isinstance(v, int) or isinstance(v, bool):
            return ("X", "not_integer")
        lo, hi = RANGE[k]
        if not lo <= v <= hi:
            return ("X", "out_of_range")
    dev = args[req[0]]
    val = args["speed"] if name == "set_motor_speed" else 0
    return ("D", op, dev, val)


def expected_indexed(tokens, decode):
    """[(index of the call's <tool_call> token, outcome), ...]"""
    return [(start, judge(decode(body)) if closed else ("X", "aborted"))
            for closed, body, start in split_calls(tokens)]


def expected(tokens, decode):
    return [e for _, e in expected_indexed(tokens, decode)]


def fmt(e):
    return " ".join(str(x) for x in e)


def make_decoder(tokenizer_path):
    from tokenizers import Tokenizer
    tk = Tokenizer.from_file(tokenizer_path)
    return lambda ids: tk.decode(ids, skip_special_tokens=False)


def read_mem(path):
    with open(path) as f:
        return [int(x, 16) for x in f.read().split()]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mem", nargs="+")
    ap.add_argument("--tokenizer", required=True)
    a = ap.parse_args()
    decode = make_decoder(a.tokenizer)
    for m in a.mem:
        exp = expected(read_mem(m), decode)
        out = m[:-4] + ".expect"
        with open(out, "w") as f:
            f.write("".join(fmt(e) + "\n" for e in exp))
    print(f"wrote {len(a.mem)} .expect files", file=sys.stderr)


if __name__ == "__main__":
    main()
