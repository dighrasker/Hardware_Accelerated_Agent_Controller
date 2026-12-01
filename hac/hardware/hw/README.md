# HAC — Shared Definitions + Frontend

This is the first half of the Hardware Agent Controller pipeline: everything from
"a Qwen3 token ID arrives" up to "the parser receives a clean ASCII byte stream".

```
.mem trace ──► token_detokenizer ──► json_tool_parser ──► cmd_dispatcher ──► peripherals
   (TB)        └─ token_rom          (Person B)           (Person B)          (Person B)
               └─ hac_pkg (shared by everyone)
```

## Files

| File | What it is |
|---|---|
| `rtl/hac_pkg.sv` | Shared constants and types. The contract between both halves of the design. |
| `rtl/token_detokenizer.sv` | Frontend: gatekeeper + ROM lookup + serializer. |
| `rtl/token_rom.sv` | **Generated.** Token ID → ASCII bytes, as a `case` statement. |
| `sw/hac_token_rom.h` | **Generated.** Same table for the gem5 C++ parser. |
| `scripts/gen_token_rom.py` | Builds the ROM (both versions) from the traces (+ optional `tokenizer.json`). |
| `scripts/frontend_golden.py` | Python reference model: what beats the frontend *should* produce. |
| `tb/tb_frontend.sv` | Self-checking testbench, with random LLM delays and parser stalls. |
| `traces/` | Your Qwen traces, plus `synth_think_abort.mem` (edge cases the real traces don't hit). |

```bash
make regress                 # Verilator: all 11 traces x 4 timing modes x 3 seeds
SIM=vcs make regress         # same thing in VCS
make sim T=multiple_calls GAP=40 BP=40     # one trace, with stress, prints the stream
make rom TOKENIZER=~/Qwen3-0.6B/tokenizer.json   # final ROM from the full vocab
```

---

## 1. `hac_pkg.sv`: the shared definitions

A package is SystemVerilog's version of a shared header file. Every module starts
with `import hac_pkg::*;`, so both of you use the same widths, IDs, and struct
layouts. If one person changes the package, both halves still use the same definitions.

**Token constants.** Qwen3's vocab is 151,936 entries, so a token ID needs 18 bits
(`TOKEN_W`). The special tokens (`<tool_call>` = 151657, `</tool_call>` = 151658,
`<think>`/`</think>`, `<|im_end|>`) are always a **single** token, never split by BPE.
That's why the RTL can spot them with one 18-bit comparator in the same cycle the
token arrives.

**`MAX_TOK_BYTES = 16`.** This is the longest string one ROM token can expand to. The traces
contain `_temperature` (12 bytes) as a single token, so the 8-byte limit in the
original plan would have truncated it.

**The beat interface (`hac_beat_t`).** This is the main design decision. The
frontend → parser link is a single valid/ready stream of 11-bit *beats*:

| kind | meaning | parser should… |
|---|---|---|
| `BEAT_START` | `<tool_call>` accepted | reset all parse state |
| `BEAT_CHAR` | one ASCII byte in `data` | feed the FSM |
| `BEAT_END` | `</tool_call>` accepted; `err=1` if a token in the call wasn't in the ROM | validate, emit a command (or drop if `err`) |
| `BEAT_ABORT` | call ended without `</tool_call>` | drop the call, go idle |

Start/end travel **in-band** with the characters. If `start_of_call` and `end_of_call`
were separate pulse wires next to the byte stream (as in the original plan), `</tool_call>`
could arrive while the serializer is still shifting out the bytes of `}}\n`. The
parser would then see "end" *before* the last characters. Putting them in the same
stream makes that ordering bug impossible.

Every call reaches the parser as exactly `START CHAR* END` or `START CHAR* ABORT`.

**`hac_cmd_t` / `tool_op_e` / `hac_err_e`.** These are the parser → dispatcher packet types, defined
here so Person B can start against them. The `valid` bit was moved *out* of the
struct: a valid inside the data is easy to confuse with the handshake valid.

**Keyword constants (`KW_*`).** `"read_temperature"` and friends as 128-bit
vectors. A string literal in SV puts the first character in the top byte, which
matches a shift register filled with `sr <= {sr, ch}`. After the parser shifts in
`name`, `sr == KW_NAME` is true.

---

## 2. `token_rom.sv` and the generator

**Why a ROM?** BPE splits words unpredictably: `read_temperature` arrives as
`read` + `_temperature`, and `sensor_id` as `sensor` + `_id`. Matching token
IDs directly would require knowing every possible split. Instead, the frontend
turns each token back into characters, and the parser only deals with characters.

**Why not all 151k tokens?** Only tokens that can appear in a valid tool call are
needed. The generator keeps a token if, after removing JSON punctuation and
whitespace, the rest is empty (`{"`, `":`, `}}\n`), a number (`0`, `-`), or a
**substring of a keyword** (`read`, `_temp`, `erature`, `_id`, …). That covers every
possible BPE split of the 9 keywords in 59 entries (from the traces). With the full
`tokenizer.json` it adds every other fragment Qwen *could* use.

**Why a `case` statement?** A synthesis tool turns a constant `case` into a small block
of decoder logic. There's no RAM, no `$readmemh`, and no extra clock cycle. The lookup
happens in the same cycle the token is presented.

**The 256 byte tokens.** Qwen uses byte-level BPE, and IDs 0–255 are single bytes in a
fixed order (`'!'`=0 … `'~'`=93, `'\n'`=198, `' '`=220). The generator includes these
itself and checks them against every single-byte token in the traces, so every digit,
letter, and punctuation mark is always covered.

**Same table for software.** `sw/hac_token_rom.h` is written from the same data, so
the gem5 parser detokenizes identically. Give it to the software team, and
regenerate both files together if anything changes.

---

## 3. `token_detokenizer.sv`: the frontend

Three blocks, top to bottom in the file:

**(a) Classify (combinational).** Five comparators: is this `<tool_call>`, `</tool_call>`,
end-of-sequence, `<think>`, `</think>`? Plus the ROM lookup. All of it happens in the
cycle the token is presented.

**(b) Decide (one `always_comb`).** Given the current state, what beats would this
token produce?

| current state | token | produces |
|---|---|---|
| inside `<think>` | anything | nothing (`<tool_call>` inside reasoning is ignored) |
| any | `<tool_call>` | `START` (or `ABORT, START` if a call was already open) |
| in a call | `</tool_call>` | `END` with the sticky error bit |
| in a call | `<\|im_end\|>` / EOS | `ABORT` (the `malformed_missing_close` case) |
| in a call | ROM hit | one `CHAR` per byte |
| in a call | ROM miss | nothing, but sets the sticky `call_err` |
| outside a call | anything else | nothing |

**(c) Serialize (holding buffer).** `hb` holds up to 16 beats, `hb_cnt` says how
many, and `hb_pos` says which one is on the output. One beat leaves per cycle when
`beat_ready` is high.

The ready logic is the one line to understand:
```systemverilog
assign hb_free   = (hb_cnt == 0) || (beat_fire && hb_last);
assign tok_ready = hb_free || !load;
```
- The next token is accepted **in the same cycle** the last beat of the previous one
  leaves, so there's no bubble. A k-byte token costs exactly k cycles.
- Tokens that produce nothing (prose, `<think>` content, ROM misses) are **always**
  accepted, at 1 token/cycle, even while the buffer is busy.
- If the parser stalls (`beat_ready=0`), the buffer stays full, `tok_ready` drops, and
  the stall propagates back to the source. That's how backpressure from a busy
  peripheral eventually reaches the token stream.

**`call_start`.** A 1-cycle pulse on the exact cycle `<tool_call>` is accepted
(`tok_valid && tok_ready`). This is the agreed **start** point of the latency
measurement. Person B's dispatcher starts its counter on it. The gem5 side should
start its timer when it reads token 151657.

**Counters.** `cnt_tokens`, `cnt_call_tokens`, `cnt_unknown`, `cnt_aborts`, and
`cnt_stall` are free instrumentation for the report.

---

## 4. Verification

`tb_frontend.sv` reads a `.mem` file, drives tokens, and compares every beat
against `build/gold/<trace>.gold` from the Python reference model. It also asserts
that a beat never changes while stalled, that every token was accepted, and that no
beats are missing or extra. `+GAP` adds random idle cycles between tokens (slow LLM).
`+BP` randomly drops `beat_ready` (busy parser).

Results: **132/132 runs pass**. That's 11 traces × {no stalls, slow LLM 50%, parser stalls
60%, both 40%} × 3 seeds.

What the parser sees for the trickier traces:
```
malformed_missing_close  <START>\n{"name": "read_temperature", ... {"sensor_id": 0}}\n<ABORT>
malformed_unknown_tool   <START>\n{"name": "", "arguments": {"sensor_id": 0}}\n<END err=1>
synth_think_abort        <START>\n{"name": "read_temperature<ABORT>      <- new <tool_call> cut it off
                         <START>\n{"name": "capture_image", ...}}\n<END err=0>
```
(`unknown` and `_tool` aren't keyword fragments, so they miss the ROM and the call is
flagged rather than passing garbage to the parser.) `malformed_invalid_json` passes
through as a normal `END err=0`. Catching `"sensor_id":}` is the parser's job.

**Frontend latency (no stalls):** about 1 cycle per character in the call. For example,
`single_temperature` goes from `<tool_call>` accept to the END beat in 64 cycles (63
beats). This is the main cost in the pipeline. See "speedups" below.

---

## 5. Things to agree on with Person B / the software team

1. **The beat interface** above. Person B's parser consumes `hac_beat_t` with
   valid/ready, not separate `start_of_call`/`end_of_call` wires.
2. **ABORT handling:** should the parser emit an `hac_cmd_t` with `err=ERR_ABORTED`
   so the dispatcher can count drops, or just go idle? (Suggestion: emit it, so the
   drop count is in one place.)
3. **ROM = shared vocabulary:** the software parser uses `sw/hac_token_rom.h`.
4. **Latency boundaries:** start = `call_start` (accept of 151657), stop = the cycle
   the dispatcher's request to the peripheral is accepted.
5. **.mem format:** one 5-hex-digit ID per line, no end marker (the TB counts lines).

## 6. Possible speedups (if latency numbers need help)

- **Strip whitespace in the ROM:** JSON whitespace outside strings doesn't matter,
  and none of our keywords contain spaces. Dropping it saves about 6 cycles per call.
- **2–4 bytes per beat:** widen `data` and have the parser consume several characters
  per cycle. This cuts latency roughly in proportion, at the cost of a wider parser.
- **Token-level fast path:** since the ROM already knows each token's text, common
  tokens like `read`+`_temperature` could be matched as tokens (1 cycle each) and use
  the character path only as a fallback.
