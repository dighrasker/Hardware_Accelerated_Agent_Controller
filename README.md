# Hardware-Accelerated Agent Controller (HAC) for Autonomous Edge AI Loops

[![SystemVerilog](https://img.shields.io/badge/RTL-SystemVerilog-3B5BDB?style=flat-square)](#architecture)
[![Verification](https://img.shields.io/badge/Parser%20Correctness-790%2F790%20(100%25)-0CA678?style=flat-square)](#metric-4--parser--validator-correctness)
[![Dispatch Latency](https://img.shields.io/badge/Dispatch%20Latency-3%20Cycles%20Deterministic-1C7ED6?style=flat-square)](#metrics-1--2--tool-call--dispatch-latency)
[![Area](https://img.shields.io/badge/Core%20Area-4%2C152%20%C2%B5m%C2%B2%20(45nm)%20%7C%201%2C287%20LUT4-7048E8?style=flat-square)](#metrics-5--6--hardware-area--clock-frequency)
[![Course](https://img.shields.io/badge/UMich-EECS%20573-F08C00?style=flat-square)](#)

> **Eliminating the CPU–NPU control-loop bottleneck in edge AI agents by parsing streaming LLM tool calls and dispatching peripheral commands directly in hardware.**

---

## Overview

Modern autonomous Edge AI agents run continuous **perception → think → action** loops on local Small Language Models (such as Qwen3). Today, every tool invocation forces an OS interrupt back to the host CPU to detokenize token IDs, parse JSON payloads, validate schemas, and issue peripheral commands—adding substantial control-loop latency and waking the CPU on every action.

The **Hardware Agent Controller (HAC)** is a lightweight, synthesizable SystemVerilog coprocessor that sits directly on the NPU's streaming token output. It monitors raw 18-bit Qwen3 token IDs at line rate, filters out prose and `<think>...</think>` reasoning blocks in a single cycle, detokenizes and validates structured JSON tool calls entirely in hardware, and autonomously dispatches commands to edge peripherals (`read_temperature`, `capture_image`, `set_motor_speed`)—with **zero host CPU intervention**.

---

## Key Results at a Glance

Evaluated across **630 RTL simulations** (14 hand-written traces + 300 randomly generated Qwen3 traces under both back-to-back and staggered token arrival + 2 sustained throughput traces), **post-place-and-route FPGA STA** (Lattice ECP5-85F), and **45nm ASIC standard-cell synthesis** (Nangate 45nm Open Cell Library):

| Metric | Priority | Measured Result |
|---|---|---|
| **Closing token → Request latency** (`</tool_call>` → peripheral req) | Primary | **3.0 cycles** deterministic (min = median = max = 3)<br>**26.9 ns** @ 111.5 MHz FPGA · **4.3 ns** @ 700 MHz ASIC |
| **Opening token → Request latency** (`<tool_call>` → peripheral req) | Primary | **68.3 cycles** mean (58–83 cyc; **74.0 cyc** incl. peripheral `ack`)<br>**612.8 ns** @ 111.5 MHz FPGA · **97.6 ns** @ 700 MHz ASIC |
| **Total trace processing latency** (first token → full trace drain) | Primary | **189.5 cycles** mean ctrl drain / **191.8 cycles** mean E2E (`ack`) across 314 traces<br>**1,699.5 ns** / **1,719.8 ns** @ FPGA · **270.7 ns** / **273.9 ns** @ ASIC |
| **Token throughput** (full `trace_ctrl_cycles`) | Primary | **0.357 tok/cyc** calls-only (**39.8M** FPGA / **249.7M** ASIC tok/s)<br>**0.624 tok/cyc** mixed stream (**69.5M** FPGA / **436.5M** ASIC tok/s)<br>**1.000 tok/cyc** prose / `<think>` (**111.5M** FPGA / **700.0M** ASIC tok/s) |
| **Parser correctness** (vs. formal Python spec) | Primary | **790 / 790 (100.00%)** back-to-back & **790 / 790 (100.00%)** staggered<br>501/501 valid dispatches · 289/289 malformed calls safely dropped |
| **Hardware area** (`hac_core_wrap`) | Secondary | **1,287 LUT4s (1.54%)**, **313 FFs (0.37%)**, 0 BRAM, 0 DSP (ECP5-85F)<br>**915 LUTs**, **314 FFs**, 27 CARRY4 (Xilinx 7-series)<br>**4,151.7 µm²** (2,779 cells, 312 FFs, Nangate 45nm ASIC) |
| **Maximum clock frequency (Fmax)** | Secondary | **111.50 MHz** post-P&R STA (Lattice ECP5-85F, PASS @ 110 MHz)<br>**~910 MHz** pre-route STA / **~700 MHz** conservative post-route (Nangate 45nm) |

---

## Architecture

The HAC pipeline cleanly decouples BPE token decoding from JSON parsing via a valid/ready **in-band beat interface** (`BEAT_START`, `BEAT_CHAR`, `BEAT_END`, `BEAT_ABORT`):

```mermaid
flowchart LR
    NPU["NPU Token Stream<br/>(18-bit Qwen3 IDs)"] --> DET["token_detokenizer<br/>Gatekeeper + &lt;think&gt; Filter<br/>+ Zero-Bubble Serializer"]
    ROM["token_rom<br/>(Combinational Keyword<br/>Fragment LUT)"] --> DET
    DET -->|"hac_beat_t<br/>(START / CHAR / END / ABORT)"| PARSE["json_tool_parser<br/>Streaming FSM + Schema<br/>& Range Validator"]
    PARSE -->|"hac_cmd_t<br/>(opcode, id, value, err)"| DISP["cmd_dispatcher<br/>Peripheral Router<br/>+ Latency Counters"]
    DISP --> TEMP["Temperature Sensor<br/>read_temperature(sensor_id)"]
    DISP --> CAM["Camera Controller<br/>capture_image(camera_id)"]
    DISP --> MOT["Motor Controller<br/>set_motor_speed(motor_id, speed)"]
```

### Microarchitectural Highlights
- **Single-Cycle Token Gating:** Special control tokens (`<tool_call>` = `151657`, `</tool_call>` = `151658`, `<think>`, `</think>`, `<|im_end|>`) are matched in one cycle with 18-bit comparators. Prose and reasoning tokens outside active calls are discarded at **1.000 token/cycle**.
- **Compact Keyword-Subset Token ROM:** Instead of storing all 151,936 Qwen3 vocabulary entries, `token_rom.sv` synthesizes a pure combinational decoder covering only JSON punctuation, digits, and BPE substrings of valid tool/argument keywords—requiring **0 BRAMs** and **0 extra lookup cycles**.
- **In-Band Framing (`hac_beat_t`):** Carrying `START`/`END`/`ABORT` markers in-band with ASCII bytes eliminates race conditions between closing tags and multi-byte token serialization.
- **Strict Hardware Schema Validation:** `json_tool_parser.sv` validates tool names, exact argument sets (rejecting missing or wrong-tool keys), integer syntax, and numeric bounds (`ID ∈ [0, 255]`, `speed ∈ [-32768, 32767]`), silently dropping malformed or aborted calls without corrupting subsequent traffic.
- **Deterministic 3-Cycle Dispatch & Pipelined Per-Call Timers:** Once `</tool_call>` arrives, `cmd_dispatcher.sv` validates and raises the target peripheral's request line in exactly **3 clock cycles**. Rather than a single timer that would reset when consecutive calls overlap, `cmd_dispatcher` uses **per-call timestamp FIFOs (`start_ts`, `close_ts`, `TS_DEPTH=8`)** so overlapping pipelined calls are timed independently all the way through peripheral `ack`.

---

## Evaluation & Graphs

### Closing Token → Request & Opening Token → Request Latency

![HAC Tool-Call and Dispatch Latency](hac/results/figures/latency_breakdown.png)

- **Opening token → Request latency** (`<tool_call>` → peripheral request) averages **68.3 cycles** across 501 valid tool calls (`capture_image`: 62.1 cyc, `read_temperature`: 64.6 cyc, `set_motor_speed`: 77.2 cyc), dominated by streaming JSON character serialization (~1 cycle/byte). All the way to peripheral `ack` averages **74.0 cycles** (**663.7 ns** FPGA / **105.7 ns** ASIC).
- **Closing token → Request latency** (`</tool_call>` → peripheral request) is a **deterministic 3.0 cycles** across every single call—**26.9 ns** on the 111.5 MHz ECP5 FPGA and **4.3 ns** at 700 MHz in 45nm ASIC.
- Under real edge LLM decode pacing (~20–50 tokens/s), detokenization overlaps completely with token generation, leaving only the **3-cycle dispatch latency** on the critical path after the final token arrives.

---

### Total Trace Processing Latency & Pipelined Multi-Call Execution

![Total Trace Processing Latency and Pipelined Multi-Call Verification](hac/results/figures/trace_processing_and_pipelining.png)

- **Total trace processing latency** is measured from the first token offered all the way until the final call in the trace finishes processing (never cut off at last-token accept):
  - **Controller drain (first token → last peripheral request):** **189.5 cycles** mean (28–382 cyc) across all 314 standard traces (**1,699.5 ns** FPGA / **270.7 ns** ASIC); `perf_calls_only` (200 calls) = **13,525 cycles**; `perf_mixed` = **4,575 cycles**.
  - **Full end-to-end drain (first token → last peripheral ack):** **191.8 cycles** mean (28–390 cyc) (**1,719.8 ns** FPGA / **273.9 ns** ASIC); `perf_calls_only` = **13,530 cycles**; `perf_mixed` = **4,580 cycles**.
- **Pipelined timing proof (zero timer resets):** Across our suite, **394 tool calls** started before the previous call's peripheral `ack` (**375 before the previous call's peripheral `req`**). As shown on the right, Call 1 enters the frontend at cycle 61 while Call 0 is still awaiting peripheral request (cycle 62) and ack (cycle 70)—yet both calls retain exact independent latencies (`req=58c / e2e=66c` and `req=75c / e2e=79c`) with **0 mismatches** between RTL hardware counters (`total_ctrl_latency`, `total_dispatch_latency`, `total_e2e_latency`) and testbench monitors.

---

### Metric 3 — Token Throughput

![HAC Token Throughput Analysis](hac/results/figures/throughput_analysis.png)

- On dense back-to-back tool calls (`perf_calls_only`: 4,824 tokens / 200 calls), HAC sustains **0.357 tokens/cycle** (**39.8M tok/s** on FPGA, **249.7M tok/s** on 45nm ASIC).
- On realistic mixed agent streams (`perf_mixed`: prose + `<think>` + 40 calls), throughput rises to **0.624 tokens/cycle** (**69.5M tok/s** FPGA, **436.6M tok/s** ASIC).
- Outside tool calls, prose and reasoning tokens drain at **1.000 token/cycle** (**111.5M tok/s** FPGA, **700.0M tok/s** ASIC)—over **795,000× faster** than typical edge LLM token generation (~50 tok/s).

---

### Metric 4 — Parser & Validator Correctness

![HAC Parser Correctness Verification](hac/results/figures/parser_correctness.png)

- Every trace is graded independently against a formal Python reference spec (`hac/hardware/hw/scripts/expected_calls.py`) decoded with Qwen3's full vocabulary.
- HAC achieves **790 / 790 (100.00%)** accuracy across all 8 call classes—including 7 categories of malformed/adversarial calls (`extra_arg`, `not_integer`, `bad_json`, `aborted`, `missing_arg`, `unknown_tool`, `out_of_range`)—both back-to-back (`GAP=0`) and with 30% random inter-token delays (`GAP=30`), with **0 testbench errors**.

---

### Metrics 5 & 6 — Hardware Area & Clock Frequency

![HAC Hardware Area and Fmax](hac/results/figures/area_and_fmax.png)

- **Tiny Silicon & FPGA Footprint (`hac_core_wrap`):**
  - **Lattice ECP5-85F (post-P&R):** **1,287 LUT4s** (1.54% of chip), **313 FFs** (0.37%), **0 BRAM**, **0 DSP** — achieving **111.50 MHz** routed Fmax (PASS at 110 MHz).
  - **Xilinx 7-series (Yosys `synth_xilinx`):** **915 LUTs**, **314 FFs**, **27 CARRY4**.
  - **Nangate 45nm ASIC (Yosys + ABC):** **4,151.7 µm²** (0.00415 mm²; 2,779 cells: 312 flip-flops + 2,467 combinational gates), with a combinational critical path of **899 ps** → **~910 MHz** pre-routing STA (**~700 MHz** with a conservative ~25% routing derate).
- Adding the full 32-bit telemetry counters (`hac_top`) brings area to 11,795.8 µm² (45nm) / 1,140 LUTs + 1,130 FFs (Xilinx 7-series).
- `syn-check` verified **IDENTICAL RESULTS** across all 630 simulations between the original SystemVerilog RTL and the Yosys synthesis source.

---

## Repository Structure

```text
Hardware_Accelerated_Agent_Controller/
├── README.md                          # Project overview, architecture, and evaluation graphs
└── hac/
    ├── METRICS.md                     # Detailed methodology & CAEN/gem5/DC instructions
    ├── results/                       # Saved evaluation outputs & plotting script
    │   ├── METRICS_RESULTS.md         # Full 6-metric numeric report
    │   ├── hw_calls.csv               # Per-call timestamps & latencies (630 runs)
    │   ├── hw_traces.csv              # Per-trace cycle & throughput metrics
    │   ├── hw_summary_fpga_111mhz.md  # Metrics converted at 111.5 MHz (ECP5 FPGA)
    │   ├── hw_summary_asic_700mhz.md  # Metrics converted at 700 MHz (45nm ASIC)
    │   ├── yosys_summary.md           # Yosys Xilinx 7-series & gate-level counts
    │   ├── plot_metrics.py            # Reproducible Matplotlib chart generator
    │   └── figures/                   # Generated PNG graphs embedded above
    ├── hardware/hw/
    │   ├── rtl/                       # Synthesizable SystemVerilog RTL
    │   │   ├── hac_pkg.sv             # Shared types, token constants, keyword vectors
    │   │   ├── token_rom.sv           # Generated combinational BPE fragment ROM
    │   │   ├── token_detokenizer.sv   # Frontend gatekeeper + zero-bubble serializer
    │   │   ├── json_tool_parser.sv    # Streaming JSON parser + schema/range validator
    │   │   ├── cmd_dispatcher.sv      # Peripheral router + latency counters
    │   │   └── hac_top.sv             # Top-level HAC integration
    │   ├── sim/sim_peripherals.sv     # Cycle-accurate mock Temp, Camera, Motor models
    │   ├── tb/                        # Self-checking SystemVerilog testbenches
    │   ├── syn/                       # Yosys, FPGA, and Design Compiler synthesis scripts
    │   ├── scripts/                   # Trace generator, formal spec, metrics runner
    │   ├── traces/                    # 14 hand-written + 300 random + 2 perf Qwen3 traces
    │   └── Makefile                   # Unified simulation, metrics, and synthesis flow
    ├── software/                      # C++ CPU baseline (native & gem5 ARM timing flow)
    ├── tokenizer/                     # Qwen3 tokenizer.json & binary decoder vocabulary
    └── token_traces_scripts/          # Offline LLM trace capture scripts
```

---

## Quick Start — Reproducing the Metrics

### Prerequisites
- **RTL Simulation & Synthesis:** [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) (bundles `verilator`, `yosys`, and `nextpnr-ecp5`) or Homebrew (`verilator`, `yosys`)
- **Python 3:** `pip install tokenizers matplotlib numpy`

### 1. Run Hardware Simulation & Metrics (Metrics 1–4)
```bash
cd hac/hardware/hw
make sim                        # Sanity check: all 14 hand-written traces (PASS/FAIL)
make metrics                    # Full 630-run evaluation -> build/metrics/hw_summary.md
make metrics FMAX_MHZ=111.5     # Convert cycles -> ns and tokens/sec at FPGA Fmax
```
*(On Synopsys VCS / CAEN, prepend `SIM=vcs`.)*

### 2. Run Equivalence Check & Synthesis (Metrics 5–6)
```bash
cd hac/hardware/hw
make syn-check                  # Proves Yosys synthesis RTL matches original RTL (IDENTICAL RESULTS)
make syn-yosys                  # Xilinx 7-series LUT/FF + generic gate synthesis -> build/syn/yosys_summary.md
# Optional (CAEN with Synopsys Design Compiler):
make fmax                       # Standard-cell clock period sweep
```

### 3. Regenerate the Graphs
```bash
python3 hac/results/plot_metrics.py
```

### 4. Run the C++ Software Baseline
```bash
cd hac/software
make && python3 run_baseline.py --mode native    # Host flow verification
# On gem5 (ARM Cortex-A / ArmO3CPU):
make metrics-gem5 GEM5=~/eecs573/gem5 CPU_GHZ=2
```

For deeper measurement methodology, counter definitions, and gem5/Design Compiler instructions, see [`hac/METRICS.md`](hac/METRICS.md) and [`hac/results/METRICS_RESULTS.md`](hac/results/METRICS_RESULTS.md).
