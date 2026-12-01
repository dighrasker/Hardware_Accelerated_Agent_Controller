# Measuring the HAC: how to get every metric

Everything runs from two places:

```
hac/hardware/hw   ->  make metrics      (metrics 1-4, RTL simulation)
                      make syn-yosys    (metric 5 estimate, no licenses needed)
                      make fmax         (metrics 5 + 6, Design Compiler on CAEN)
hac/software      ->  make metrics-gem5 GEM5=~/gem5   (same metrics for the CPU baseline)
```

Both sides use the **same traces**, the **same spec** for what's correct, and the
**same three timing events**, so the numbers are directly comparable.

| Event | Hardware (tb_hac.sv / RTL counters) | Software (main.cpp) |
|---|---|---|
| `t_start` | cycle `<tool_call>` is accepted (`call_start`) | just before processing token 151657 |
| `t_close` | cycle `</tool_call>` is accepted (`call_close`) | just before processing token 151658 |
| `t_req` | first cycle the peripheral `*_req` is high | just before `dispatcher.dispatch()` |

- **Metric 1, tool-call latency** = `t_req − t_start`
- **Metric 2, dispatch latency** = `t_req − t_close`

Peripheral latency is excluded on both sides. The hardware also reports
`<tool_call>` → peripheral ack.

---

## The traces

| Set | Where | What |
|---|---|---|
| Hand-written | `hw/traces/*.mem` | the 10 Qwen traces + 4 `synth_*` edge cases |
| Random | `hw/traces/random/` (300) | 790 calls: valid calls (all tools, edge values, both layouts) + 8 kinds of malformed call |
| Performance | `hw/traces/perf/` | `perf_calls_only` (200 calls back to back), `perf_mixed` (prose + think + 40 calls) |

`make traces` regenerates them (`NTRACES=`, `SEED=`) with Qwen3's real tokenizer.

Every trace has a `.expect` file from `scripts/expected_calls.py`, the **spec**. It
decodes the tokens with the full vocabulary and applies the tool schema. A call is
dispatched only if:
- the name is one of the 3 tools
- the arguments are exactly that tool's keys
- every value is a JSON integer, with IDs 0..255 and speed −32768..32767

Everything else is dropped. It never looks at the RTL or the C++, so it grades
both fairly.

---

## Setup (once)

| Tool | Needed for | Install |
|---|---|---|
| Python 3 + `tokenizers` | traces, spec, metrics scripts | `pip install tokenizers` |
| Verilator 5.x | RTL simulation (or use VCS on CAEN with `SIM=vcs`) | `sudo apt install verilator` / `brew install verilator` |
| Yosys (tested with 0.33) | synthesis estimate | `sudo apt install yosys` / `brew install yosys` / [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) |
| Design Compiler | real area + Fmax | CAEN |
| gem5 (ARM) + `aarch64-linux-gnu-g++` | software baseline | see the gem5 section below |

`tokenizer.json` and `decoder_vocab.bin` must be in `hac/tokenizer/`. They're already in the repo.

## Run order

```bash
cd hac/hardware/hw
make sim                # 1. sanity check: every hand-written trace should PASS
make metrics            # 2. metrics 1-4 -> build/metrics/hw_summary.md
make syn-check          # 3. proves the Yosys copy of the RTL is equivalent: must print IDENTICAL RESULTS
make syn-yosys          # 4. metric 5 estimate -> build/syn/yosys_summary.md
make fmax               # 5. CAEN: metrics 5 + 6 with Design Compiler
make metrics FMAX_MHZ=<Fmax>   # 6. redo 1-3 in ns / tokens per second

cd ../../software
make metrics-gem5 GEM5=~/gem5 CPU_GHZ=2                                  # 7. software baseline
python3 run_baseline.py --mode gem5 --gem5 ~/gem5 --cpu-ghz 2 --hw-fmax-mhz <Fmax>   # 8. comparison
```

The 300 random + 2 perf traces are already included (`hw/traces/random`,
`hw/traces/perf`). `make traces` regenerates them (`NTRACES=`, `SEED=`); then
both sides use the new ones automatically.

**About the Yosys numbers:**
- **Two designs are synthesized:**
  - `hac_core_wrap` is the controller alone: tokens in, peripheral commands out. Report this as the HAC's cost.
  - `hac_top` adds all the 32-bit latency/stat counters.
- **Yosys can't read our RTL as-is.** Its SystemVerilog support is limited, so
  `syn/prep_yosys_src.py` writes a syntax-only rewrite to `build/syn_src/`.
  Don't skip `make syn-check`: it re-runs the whole regression on that copy to prove nothing changed.
- **Gate-level path length overestimates delay.** Yosys builds 32-bit adders as ripple-carry chains.
  Use DC for Fmax.

## Metric by metric

### 1–4: RTL simulation

```bash
cd hac/hardware/hw
make metrics                    # Verilator (default)
SIM=vcs make metrics            # VCS on CAEN
make metrics FMAX_MHZ=<Fmax>    # also convert cycles -> ns and tokens/s
```

What `scripts/run_metrics.py` does:
- runs every trace through `tb/tb_hac.sv` twice: back-to-back, and with 30% random
  idle cycles between tokens
- runs the two perf traces back-to-back

It writes `build/metrics/`:
- `hw_calls.csv` — every call, every timestamp
- `hw_traces.csv` — per trace
- `hw_summary.md` — the table above

The testbench also checks that the RTL's own latency counters
(`total_ctrl_latency`, `total_dispatch_latency`) match its monitors on every run.

- **Latency methodology:** tokens are fed back-to-back (all of them already
  available), the same as the software reading a trace already in memory. With
  real LLM pacing (Qwen3-0.6B on an edge device: ~20–50 tokens/s), both sides spend
  almost all their time waiting for the next token. That's why metric 2 is the fairest
  "how much does the controller add" number.
- **Throughput:** tokens ÷ cycles from the first token offered to the last token
  accepted. tokens/s = tokens/cycle × Fmax.
- To debug one trace: `make sim T=multiple_calls`, or `make waves T=multiple_calls` (waveform in
  `hac_waves.vcd`).

### 5–6: area and Fmax with Design Compiler (CAEN)

```bash
cd hac/hardware/hw
make syn-dc                          # one run, 2.0 ns clock, top = hac_core_wrap
make syn-dc CLK_PERIOD=1.5
make fmax                            # sweeps 4.0 -> 0.8 ns, prints Fmax
LIB_DB=/path/to/lib.db make fmax     # if the default library path is wrong
```

- **Library:** `syn/dc_synth.tcl` defaults to the EECS 470 library path on CAEN.
  Check that it exists, or point `LIB_DB` at whatever `.db` you have access to
  (SAED32, NanGate45, …). Say which one in the report.
- **Area:** `build/syn/dc_*/area.rpt` → total cell area (µm²). Also run with
  `TOP=hac_top` to show the cost of the counters separately.
- **Fmax:** the sweep re-synthesizes at each clock period. The fastest period with
  slack ≥ 0 is the answer. Then rerun `make metrics FMAX_MHZ=<it>` and the software
  comparison with `--hw-fmax-mhz`.
- **Likely critical paths:** the parser's 32-bit `num_acc × 10 + digit` with range
  compares, and the 128-bit keyword compares.

### Software baseline on gem5

```bash
# once: build gem5 for ARM and its m5 library (takes a while)
cd ~/gem5 && scons build/ARM/gem5.opt -j8
cd ~/gem5/util/m5 && scons build/arm64/out/m5

cd hac/software
make gem5 GEM5=~/gem5                           # static AArch64 binary, -DHAC_GEM5
make metrics-gem5 GEM5=~/gem5 CPU_GHZ=2         # every trace, ArmO3CPU @ 2 GHz
python3 run_baseline.py --mode gem5 --gem5 ~/gem5 --cpu-ghz 2 --hw-fmax-mhz <Fmax>
```

- **Timestamps:** with `-DHAC_GEM5`, `hac_timing.h` uses `m5_rpns()`, gem5's
  simulated nanoseconds. It's one pseudo-instruction, so it barely disturbs the
  measurement. cycles = ns × CPU GHz.
- **Outputs:** `build/sw_summary.md` and `build/compare.md`, the HW-vs-SW table
  with speedups.
- **CPU model:** "Cortex-A class" → `ArmO3CPU` (out-of-order) with L1+L2 caches via
  `se.py`. Older gem5 versions call it `DerivO3CPU`. Report the CPU model, clock
  and caches you used.
- **Before running gem5:** make sure the AArch64 build compiles and runs (e.g. under
  `qemu-aarch64-static`), so gem5 runs don't fail on a build problem.
- **Cold vs. warm:** each trace starts a fresh process, so its first call pays for
  cold caches. The "warm" rows (200 calls in one run) show steady state. Report both.
- **Not modeled:** the interrupt / OS wake-up cost that the proposal argues about. The
  baseline polls a buffer already in memory. Either add a fixed interrupt cost per
  call and say so, or state that the measured speedup is a *lower bound*.

---

## What was changed in the existing code

| File | Change | Why |
|---|---|---|
| `rtl/json_tool_parser.sv` | `validate_packet` rejects another tool's argument | found by the random traces: `read_temperature` with an extra `speed` was being dispatched (18 of 790 calls) |
| `rtl/cmd_dispatcher.sv` | single timer → per-call timestamp FIFOs; new dispatch-latency counters | the next `<tool_call>` restarted the timer before the previous call reached its peripheral, and an aborted call cancelled the next call's timer |
| `rtl/hac_top.sv` | `call_close` pulse, new counter ports | feeds the above |
| `sim/sim_peripherals.sv` | start a new operation only on `req && !ack` | the dispatcher holds `req` for one cycle after `ack`; the models treated that as a new request, so every call ran twice on the device (e.g. two camera captures), and a following call to the same device could get an early ack |
| `tb/tb_hac.sv` | rewritten | expected values were hard-coded and several didn't match the traces; now reads `.expect` and measures per call |
| `Makefile` (hw) | merged | keeps `sim`, `regress`, `sim_fe`, `regress_fe`, `waves`, `rom`, `gold`; adds `metrics`, `traces`, `syn-*`, `fmax`. `make sim` now runs every trace through the new `tb_hac` |
| `scripts/gen_token_rom.py`, `sw/hac_token_rom.h` | updated | the repo had the new 40-entry `token_rom.sv` but the old generator and the old 59-entry C++ header |
| `software/main.cpp` | `--csv` per-call timestamps | metrics 1–3 for the software side; the measured loop is unchanged |
| `software/hac_timing.h`, `run_baseline.py` | **new** | gem5/native timing, grading, comparison |

## Making it faster (if the latency numbers need help)

Most of the tool-call latency comes from the frontend sending the JSON one character per cycle. In order of effort:
1. **Drop whitespace in the ROM:** about 6 cycles per call.
2. **2–4 characters per beat:** roughly halves or quarters the per-call latency; the
   parser consumes several characters per cycle.
3. **Token-level matching:** most tokens (`read`, `_temperature`, `":`) could advance
   the parser in one step instead of one step per character.

Dispatch latency is only a few pipeline stages (frontend → parser → dispatcher) and is already near its minimum.
