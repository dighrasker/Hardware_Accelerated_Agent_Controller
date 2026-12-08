#!/usr/bin/env python3
"""
gen_token_rom.py -- build the HAC Token-to-ASCII ROM.

Writes three files that MUST stay in sync (always regenerate all three):
  rtl/token_rom.sv          combinational ROM (a big case statement) for the RTL
  sw/hac_token_rom.h        the same table as a C++ header for the gem5 parser
  build/token_rom.json      the same table as JSON (used by frontend_golden.py)

Which tokens go in the ROM?
  We only need tokens that can legally appear inside a tool call. A token is
  kept if, after deleting JSON punctuation  { } [ ] " : ,  and whitespace,
  what's left is
     * empty                      e.g.  {"   ":   }}\\n   ' '
     * a number (optional '-')    e.g.  0   12   -
     * a substring of a keyword   e.g.  read  _temperature  _id  speed
  where keywords = the 3 tool names + the 6 JSON keys. This covers EVERY way
  BPE can split those words, without storing 151k entries. A token that fails
  the rule (e.g. "unknown") misses the ROM, and the frontend flags the call
  as ERR_UNKNOWN_TOKEN.

Candidate tokens come from:
  1. Qwen's 256 byte-level base tokens. Their IDs are fixed by the GPT-2
     byte-to-unicode ordering ('!'=0 ... '~'=93, '\\n'=198, ' '=220).
     Every single printable char / whitespace is therefore always covered.
  2. Every token in the trace .json files (they include decoded text).
  3. Optionally Qwen3's full tokenizer.json (--tokenizer path). Recommended
     for the final build: it adds every keyword fragment in the vocabulary,
     not just the ones that happened to show up in our traces.

Usage:
  python3 scripts/gen_token_rom.py --traces traces [--tokenizer tokenizer.json]
"""
import argparse
import glob
import json
import os
import re
import sys

TOOL_NAMES = ["read_temperature", "capture_image", "set_motor_speed"]
JSON_KEYS = ["name", "arguments", "sensor_id", "camera_id", "motor_id", "speed"]
KEYWORDS = TOOL_NAMES + JSON_KEYS
PUNCT = set('{}[]":,')
WS = set(" \t\r\n")
MAX_TOK_BYTES = 16   # must match hac_pkg::MAX_TOK_BYTES
TOKEN_W = 18         # must match hac_pkg::TOKEN_W

# Special tokens are handled by comparators in the RTL, never by the ROM.
SPECIAL = {
    151643: "<|endoftext|>", 151644: "<|im_start|>", 151645: "<|im_end|>",
    151657: "<tool_call>", 151658: "</tool_call>",
    151667: "<think>", 151668: "</think>",
}


def bytes_to_unicode():
    """GPT-2 / Qwen byte-level BPE table: byte value -> printable unicode char.
    Returns (ordered list of bytes, dict byte->char). The ORDER is also the
    token-ID order of the 256 base tokens."""
    bs = (list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1))
          + list(range(ord("®"), ord("ÿ") + 1)))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return bs, {b: chr(c) for b, c in zip(bs, cs)}


def base_tokens():
    """ID -> raw bytes for the 256 byte-level base tokens (IDs 0..255)."""
    order, _ = bytes_to_unicode()
    return {i: bytes([b]) for i, b in enumerate(order)}


def keep(text_bytes):
    """The ROM membership rule (see module docstring)."""
    try:
        text = text_bytes.decode("ascii")
    except UnicodeDecodeError:
        return False
    core = "".join(c for c in text if c not in PUNCT and c not in WS)
    if core == "" or re.fullmatch(r"-?\d*", core):
        return True
    return any(core in kw for kw in KEYWORDS)


def load_traces(trace_dir):
    """ID -> bytes for every token in the trace JSONs."""
    out = {}
    for path in sorted(glob.glob(os.path.join(trace_dir, "*.json"))):
        with open(path) as f:
            d = json.load(f)
        for t in d["tokens"]:
            out[t["id"]] = t["decoded"].encode("utf-8")
    return out


def load_tokenizer(path):
    """ID -> bytes from a HuggingFace tokenizer.json (byte-level BPE)."""
    _, b2u = bytes_to_unicode()
    u2b = {c: b for b, c in b2u.items()}
    with open(path) as f:
        tj = json.load(f)
    out = {}
    for tok, tid in tj["model"]["vocab"].items():
        try:
            out[tid] = bytes(u2b[c] for c in tok)
        except KeyError:
            pass  # not a byte-level token
    return out


def build_rom(trace_dir, tokenizer_path=None):
    base = base_tokens()
    cands = dict(base)

    trace_toks = load_traces(trace_dir)
    # Sanity check: trace IDs < 256 must agree with the byte-level table.
    for tid, b in trace_toks.items():
        if tid < 256 and base[tid] != b:
            sys.exit(f"ERROR: trace says id {tid} = {b!r}, base table says {base[tid]!r}")
    cands.update(trace_toks)

    if tokenizer_path:
        tk = load_tokenizer(tokenizer_path)
        for tid in set(tk) & set(trace_toks):
            if tk[tid] != trace_toks[tid]:
                sys.exit(f"ERROR: tokenizer.json and traces disagree on id {tid}")
        cands.update(tk)

    rom, too_long = {}, []
    for tid, b in cands.items():
        if tid in SPECIAL or not keep(b) or len(b) == 0:
            continue
        if len(b) > MAX_TOK_BYTES:
            too_long.append((tid, b))
            continue
        rom[tid] = b
    for tid, b in too_long:
        print(f"WARNING: token {tid} {b!r} is {len(b)} bytes > {MAX_TOK_BYTES}; left out",
              file=sys.stderr)
    return dict(sorted(rom.items()))


def sv_comment(b):
    return json.dumps(b.decode("ascii"))


def write_sv(rom, path):
    lw = (MAX_TOK_BYTES).bit_length()
    lines = [
        "// =============================================================================",
        "// token_rom.sv -- AUTO-GENERATED by scripts/gen_token_rom.py. DO NOT EDIT.",
        f"// {len(rom)} entries. Character k of the token is at bytes[8*k +: 8]",
        "// (first character in the LOW byte). A miss sets hit = 0.",
        "// Pure combinational logic: synthesizes to a small decoder, no RAM.",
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
        lines.append(
            f"      {TOKEN_W}'d{tid:<6}: begin len = {lw}'d{len(b):<2}; "
            f"bytes = {MAX_TOK_BYTES*8}'h{val:x}; end  // {sv_comment(b)}")
    lines += [
        "      default    : hit = 1'b0;",
        "    endcase",
        "  end",
        "endmodule",
        "",
    ]
    with open(path, "w") as f:
        f.write("\n".join(lines))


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
        cname = {"<|endoftext|>": "ENDOFTEXT", "<|im_start|>": "IM_START",
                 "<|im_end|>": "IM_END", "<tool_call>": "TOOL_START",
                 "</tool_call>": "TOOL_END", "<think>": "THINK_START",
                 "</think>": "THINK_END"}[name]
        L.append(f"constexpr uint32_t TOK_{cname:<12}= {tid};  // {name}")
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
        L.append(f"  {{{tid:>6}, {len(b):>2}, {{{arr}}}}},  // {sv_comment(b)}")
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
    ap.add_argument("--traces", default=os.path.join(root, "traces"))
    ap.add_argument("--tokenizer", help="Qwen3-0.6B tokenizer.json (optional)")
    ap.add_argument("--out-root", default=root)
    a = ap.parse_args()

    rom = build_rom(a.traces, a.tokenizer)
    for d in ("rtl", "sw", "build"):
        os.makedirs(os.path.join(a.out_root, d), exist_ok=True)
    write_sv(rom, os.path.join(a.out_root, "rtl", "token_rom.sv"))
    write_cpp(rom, os.path.join(a.out_root, "sw", "hac_token_rom.h"))
    with open(os.path.join(a.out_root, "build", "token_rom.json"), "w") as f:
        json.dump({str(k): v.decode("ascii") for k, v in rom.items()}, f, indent=1)
    longest = max(rom.items(), key=lambda kv: len(kv[1]))
    print(f"token ROM: {len(rom)} entries, longest = id {longest[0]} "
          f"{longest[1].decode()!r} ({len(longest[1])} bytes)")


if __name__ == "__main__":
    main()
