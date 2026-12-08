#!/usr/bin/env python3
"""
gen_token_rom.py -- build the HAC Token-to-ASCII ROM from Qwen3's tokenizer.json.

Writes three files that MUST stay in sync (always regenerate all three):
  rtl/token_rom.sv          combinational ROM (a case statement) for the RTL
  sw/hac_token_rom.h        the same table as a C++ header for the gem5 parser
  build/token_rom.json      the same table as JSON (used by frontend_golden.py)

How the ROM contents are chosen
-------------------------------
The ROM holds ONLY the token IDs Qwen3 uses to write a valid call to one of
our three peripheral tools. To find them, we write out every valid tool call
as text and run it through the real Qwen3 tokenizer:

  * every tool:  read_temperature(sensor_id), capture_image(camera_id),
                 set_motor_speed(motor_id, speed) -- both argument orders
  * every digit 0-9, multi-digit and negative values (Qwen always splits
    numbers into single digits, so the digit tokens cover every integer;
    the minus sign merges with what's before it: ' -' or '":-')
  * four layouts:
        spaced  {"name": "x", "arguments": {"a": 1}}   <- Qwen's own format
        compact {"name":"x","arguments":{"a":1}}
      each with and without the newlines Qwen puts inside <tool_call> ... </tool_call>

The union of the token IDs from all of those is the ROM. Anything else that
shows up inside a <tool_call> (an unknown tool name, prose, a non-canonical
split) misses the ROM, and the frontend flags the call as ERR_UNKNOWN_TOKEN.

Checks run every time:
  * the special-token IDs in tokenizer.json match hac_pkg.sv
  * the tokenizer reproduces every trace's token_ids exactly
  * every token inside a VALID trace call is in the ROM

Usage (needs:  pip install tokenizers):
  python3 scripts/gen_token_rom.py --tokenizer tokenizer.json
  python3 scripts/gen_token_rom.py --tokenizer tokenizer.json --layouts spaced-nl
"""
import argparse
import glob
import itertools
import json
import os
import sys

try:
    from tokenizers import Tokenizer
except ImportError:
    sys.exit("ERROR: needs the HuggingFace tokenizers package:  pip install tokenizers")

MAX_TOK_BYTES = 16   # must match hac_pkg::MAX_TOK_BYTES
TOKEN_W = 18         # must match hac_pkg::TOKEN_W

# tool name -> list of argument orders
TOOLS = {
    "read_temperature": [["sensor_id"]],
    "capture_image":    [["camera_id"]],
    "set_motor_speed":  [["motor_id", "speed"], ["speed", "motor_id"]],
}
# 0-9 make sure every digit token is present; the rest exercise multi-digit
# and negative numbers (the minus sign merges with the token before it).
VALUES = list(range(10)) + [42, 255, -1, -75, -100]

LAYOUTS = {   # name -> (item separator, key separator, text before, text after)
    "spaced-nl":   (", ", ": ", "\n", "\n"),   # Qwen3 Hermes format (the traces)
    "spaced-bare": (", ", ": ", "",   ""),
    "compact-nl":  (",",  ":",  "\n", "\n"),
    "compact-bare": (",", ":",  "",   ""),
}

# Special tokens are handled by comparators in the RTL, never by the ROM.
SPECIAL = {
    151643: "<|endoftext|>", 151644: "<|im_start|>", 151645: "<|im_end|>",
    151657: "<tool_call>", 151658: "</tool_call>",
    151667: "<think>", 151668: "</think>",
}
CPP_NAME = {"<|endoftext|>": "ENDOFTEXT", "<|im_start|>": "IM_START",
            "<|im_end|>": "IM_END", "<tool_call>": "TOOL_START",
            "</tool_call>": "TOOL_END", "<think>": "THINK_START",
            "</think>": "THINK_END"}


# ---------------------------------------------------------------------------
# tokenizer helpers
# ---------------------------------------------------------------------------
def bytes_to_unicode():
    """GPT-2 / Qwen byte-level BPE table: byte value -> printable unicode char."""
    bs = (list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1))
          + list(range(ord("®"), ord("ÿ") + 1)))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {b: chr(c) for b, c in zip(bs, cs)}


def load_vocab_bytes(tj):
    """token id -> the exact raw bytes that token stands for."""
    u2b = {c: b for b, c in bytes_to_unicode().items()}
    return {tid: bytes(u2b[c] for c in tok) for tok, tid in tj["model"]["vocab"].items()}


def check_specials(tj):
    added = {a["id"]: a["content"] for a in tj["added_tokens"]}
    for tid, name in SPECIAL.items():
        if added.get(tid) != name:
            sys.exit(f"ERROR: tokenizer.json has id {tid} = {added.get(tid)!r}, "
                     f"hac_pkg.sv expects {name!r}")


# ---------------------------------------------------------------------------
# enumerate valid tool calls -> token IDs
# ---------------------------------------------------------------------------
def tool_call_texts(layout):
    item_sep, key_sep, before, after = LAYOUTS[layout]
    for tool, orders in TOOLS.items():
        for order, v in itertools.product(orders, VALUES):
            obj = {"name": tool, "arguments": {k: v for k in order}}
            yield before + json.dumps(obj, separators=(item_sep, key_sep)) + after


def build_rom(tk, vocab, layouts):
    used_by = {}   # token id -> set of layouts that use it
    for layout in layouts:
        for text in tool_call_texts(layout):
            for tid in tk.encode(text, add_special_tokens=False).ids:
                used_by.setdefault(tid, set()).add(layout)
    rom = {}
    for tid in sorted(used_by):
        b = vocab[tid]
        if tid in SPECIAL:
            sys.exit(f"ERROR: special token {tid} appeared inside JSON text")
        if len(b) > MAX_TOK_BYTES:
            sys.exit(f"ERROR: token {tid} {b!r} is {len(b)} bytes > MAX_TOK_BYTES")
        rom[tid] = b
    return rom, used_by


# ---------------------------------------------------------------------------
# cross-check against the traces
# ---------------------------------------------------------------------------
def check_traces(tk, rom, trace_dir):
    print("trace check:")
    for path in sorted(glob.glob(os.path.join(trace_dir, "*.json"))):
        with open(path) as f:
            d = json.load(f)
        name = os.path.basename(path)[:-5]
        enc = tk.encode(d["generated_text"], add_special_tokens=False).ids
        if enc != d["token_ids"]:
            sys.exit(f"ERROR: tokenizer does not reproduce {name}; wrong tokenizer.json?")
        # tokens strictly inside <tool_call> ... </tool_call> (or until EOS)
        misses, inside = [], False
        for tid in d["token_ids"]:
            if tid == 151657:
                inside = True
            elif tid in (151658, 151645, 151643):
                inside = False
            elif inside and tid not in rom:
                misses.append(tid)
        valid = all(c["name"] in TOOLS for c in d.get("expected_tool_calls", []))
        if misses and valid:
            sys.exit(f"ERROR: valid trace {name} uses tokens not in the ROM: {misses}")
        note = ("ok" if not misses else
                "misses " + ", ".join(f"{t} {tk.decode([t])!r}" for t in misses)
                + "  (expected: unsupported tool -> ERR_UNKNOWN_TOKEN)")
        print(f"  {name:26s} {note}")


# ---------------------------------------------------------------------------
# writers
# ---------------------------------------------------------------------------
def show(b):
    return json.dumps(b.decode("ascii"))


def layout_note(layouts, all_layouts):
    if set(layouts) == set(all_layouts):
        return ""
    if "spaced-nl" in layouts:
        return ""
    return "  [only in: " + ", ".join(sorted(layouts)) + "]"


def write_sv(rom, used_by, layouts, path):
    lw = MAX_TOK_BYTES.bit_length()
    L = [
        "// =============================================================================",
        "// token_rom.sv -- AUTO-GENERATED by scripts/gen_token_rom.py. DO NOT EDIT.",
        f"// {len(rom)} entries: exactly the Qwen3 tokens used to write a valid call to",
        "// read_temperature / capture_image / set_motor_speed, found by running every",
        f"// valid call through Qwen3's tokenizer.json (layouts: {', '.join(layouts)}).",
        "// Character k of the token is at bytes[8*k +: 8] (first char in the LOW byte).",
        "// A miss sets hit = 0. Pure combinational logic: no RAM, no extra cycle.",
        "// =============================================================================",
        "module token_rom",
        "  import hac_pkg::*;",
        "(",
        "  input  logic [TOKEN_W-1:0]         token_id,",
        "  output logic                       hit,",
        "  output logic [TOK_LEN_W-1:0]       len,",
        "  output logic [MAX_TOK_BYTES*8-1:0] bytes",
        ");",
        "  always_comb begin",
        "    hit   = 1'b1;",
        "    len   = '0;",
        "    bytes = '0;",
        "    case (token_id)",
    ]
    for tid, b in rom.items():
        val = int.from_bytes(b, "little")
        L.append(f"      {TOKEN_W}'d{tid:<6}: begin len = {lw}'d{len(b):<2}; "
                 f"bytes = {MAX_TOK_BYTES*8}'h{val:x}; end  // {show(b)}"
                 f"{layout_note(used_by[tid], layouts)}")
    L += ["      default    : hit = 1'b0;", "    endcase", "  end", "endmodule", ""]
    with open(path, "w") as f:
        f.write("\n".join(L))


def write_cpp(rom, path):
    L = [
        "// hac_token_rom.h -- AUTO-GENERATED by scripts/gen_token_rom.py. DO NOT EDIT.",
        "// Identical table to rtl/token_rom.sv so the gem5 software parser and the",
        "// HAC hardware detokenize tokens exactly the same way.",
        "#pragma once",
        "#include <cstddef>",
        "#include <cstdint>",
        "",
        "namespace hac {",
        "",
    ]
    for tid, name in sorted(SPECIAL.items()):
        L.append(f"constexpr uint32_t TOK_{CPP_NAME[name]:<12}= {tid};  // {name}")
    L += [
        "",
        f"constexpr std::size_t kMaxTokBytes = {MAX_TOK_BYTES};",
        "",
        "struct TokenRomEntry {",
        "  uint32_t id;",
        "  uint8_t  len;",
        f"  uint8_t  bytes[{MAX_TOK_BYTES}];",
        "};",
        "",
        "// Sorted by id (binary-searchable).",
        "inline constexpr TokenRomEntry kTokenRom[] = {",
    ]
    for tid, b in rom.items():
        arr = ", ".join(f"0x{x:02x}" for x in b)
        L.append(f"  {{{tid:>6}, {len(b):>2}, {{{arr}}}}},  // {show(b)}")
    L += [
        "};",
        "inline constexpr std::size_t kTokenRomSize = sizeof(kTokenRom) / sizeof(kTokenRom[0]);",
        "",
        "// Returns nullptr on a miss (same meaning as hit == 0 in the RTL).",
        "inline const TokenRomEntry* lookup_token(uint32_t id) {",
        "  std::size_t lo = 0, hi = kTokenRomSize;",
        "  while (lo < hi) {",
        "    std::size_t mid = (lo + hi) / 2;",
        "    if (kTokenRom[mid].id == id) return &kTokenRom[mid];",
        "    if (kTokenRom[mid].id < id) lo = mid + 1; else hi = mid;",
        "  }",
        "  return nullptr;",
        "}",
        "",
        "}  // namespace hac",
        "",
    ]
    with open(path, "w") as f:
        f.write("\n".join(L))


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tokenizer", required=True, help="Qwen3-0.6B tokenizer.json")
    ap.add_argument("--traces", default=os.path.join(root, "traces"))
    ap.add_argument("--layouts", default=",".join(LAYOUTS),
                    help=f"comma list from {list(LAYOUTS)} (default: all)")
    ap.add_argument("--out-root", default=root)
    a = ap.parse_args()

    layouts = [x.strip() for x in a.layouts.split(",") if x.strip()]
    for x in layouts:
        if x not in LAYOUTS:
            sys.exit(f"ERROR: unknown layout {x!r}")

    with open(a.tokenizer, encoding="utf-8") as f:
        tj = json.load(f)
    check_specials(tj)
    tk = Tokenizer.from_file(a.tokenizer)
    vocab = load_vocab_bytes(tj)

    rom, used_by = build_rom(tk, vocab, layouts)
    check_traces(tk, rom, a.traces)

    for d in ("rtl", "sw", "build"):
        os.makedirs(os.path.join(a.out_root, d), exist_ok=True)
    write_sv(rom, used_by, layouts, os.path.join(a.out_root, "rtl", "token_rom.sv"))
    write_cpp(rom, os.path.join(a.out_root, "sw", "hac_token_rom.h"))
    with open(os.path.join(a.out_root, "build", "token_rom.json"), "w") as f:
        json.dump({str(k): v.decode("ascii") for k, v in rom.items()}, f, indent=1)

    longest = max(rom.items(), key=lambda kv: len(kv[1]))
    print(f"token ROM: {len(rom)} entries (layouts: {', '.join(layouts)}), longest = "
          f"id {longest[0]} {longest[1].decode()!r} ({len(longest[1])} bytes)")


if __name__ == "__main__":
    main()
