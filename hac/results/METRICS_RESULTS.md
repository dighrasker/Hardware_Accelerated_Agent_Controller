# Hardware Agent Controller (HAC) — Evaluation Metrics Report

All required primary and secondary metrics measured locally using open-source EDA tools (no CAEN licenses required):
- **RTL Simulation (Primary Metrics + Correctness):** Verilator 5.055 (`tb_hac.sv`, 630 simulations across 14 hand-written + 300 random + 2 performance traces, 0 testbench errors).
- **Pipelined Multi-Call Verification:** `cmd_dispatcher.sv` uses per-call timestamp FIFOs (`TS_DEPTH=8`) rather than a single resettable timer. Across all traces, **394 overlapping tool calls** started before the previous call's peripheral `ack` (**375 before the previous call's peripheral `req`**) with **0 timer resets** and exact agreement between RTL hardware counters (`total_ctrl_latency`, `total_dispatch_latency`, `total_e2e_latency`) and testbench monitors.
- **FPGA Synthesis & Place-and-Route (Area & Fmax):** Yosys 0.71 + `nextpnr-ecp5` targeting Lattice ECP5-85F (40nm edge FPGA, speed grade 8, post-routing STA) and Yosys `synth_xilinx` (Xilinx 7-series LUT/FF estimate).
- **ASIC Standard-Cell Synthesis (Area & Fmax):** Yosys 0.71 + ABC mapped to the **Nangate 45nm Open Cell Library** (`NangateOpenCellLibrary_typical.lib`, 1.1V, 25°C, typical corner).
- **Equivalence Verification:** `syn-check` confirmed **IDENTICAL RESULTS** across all 630 simulations between the original SystemVerilog RTL and the Yosys synthesis copy (`build/syn_src/`).

---

## Summary Table (Primary & Secondary Metrics)

| Metric | Priority | Measured Result |
|---|---|---|
| **Closing token → Request latency** (`</tool_call>` → periph req) | Primary | **3 / 3.0 / 3 / 3 cycles** (deterministic)<br>• **26.9 ns** @ 111.5 MHz (ECP5 FPGA)<br>• **4.3 ns** @ 700 MHz (45nm ASIC est.) |
| **Opening token → Request latency** (`<tool_call>` → periph req) | Primary | **58 / 68.3 / 65 / 83 cycles** (min / mean / median / max)<br>• **612.8 ns** mean @ 111.5 MHz (ECP5 FPGA)<br>• **97.6 ns** mean @ 700 MHz (45nm ASIC est.)<br>*(End-to-end incl. peripheral `ack`: **66 / 74.0 / 72 / 87 cycles** = 663.7 ns FPGA / 105.7 ns ASIC)* |
| **Total trace processing latency** (first token → full trace drain) | Primary | • **Controller drain (→ last periph req, 314 traces):** **28 / 189.5 / 182 / 382 cycles** (**1,699.5 ns** mean FPGA / **270.7 ns** ASIC)<br>• **Full E2E drain (→ last periph ack, 314 traces):** **28 / 191.8 / 183 / 390 cycles** (**1,719.8 ns** mean FPGA / **273.9 ns** ASIC)<br>• `perf_calls_only` (4,824 tok, 200 calls): **13,525 ctrl cyc** / **13,530 e2e cyc**<br>• `perf_mixed` (2,853 tok, 40 calls): **4,575 ctrl cyc** / **4,580 e2e cyc** |
| **Token throughput** (over full `trace_ctrl_cycles`) | Primary | • `perf_calls_only` (200 calls): **0.357 tok/cyc** → **39.77M tok/s** (FPGA) / **249.67M tok/s** (ASIC)<br>• `perf_mixed` (prose + think + 40 calls): **0.624 tok/cyc** → **69.53M tok/s** (FPGA) / **436.52M tok/s** (ASIC)<br>• Prose / `<think>` tokens: **1.000 tok/cyc** → **111.50M tok/s** (FPGA) / **700.00M tok/s** (ASIC) |
| **Parser correctness** (vs. formal Python spec) | Primary | **790 / 790 = 100.00%** (501/501 should-dispatch, 289/289 should-drop)<br>**790 / 790 = 100.00%** under 30% random inter-token gaps |
| **Hardware area** (`hac_core_wrap`, functional core) | Secondary | • **Xilinx 7-series (Yosys):** **915 LUTs**, **314 FFs**, 27 CARRY4<br>• **Lattice ECP5-85F (P&R):** **1,287 LUT4s (1.54%)**, **313 FFs (0.37%)**, 0 BRAM, 0 DSP<br>• **Nangate 45nm ASIC:** **4,151.7 µm²** (2,779 cells; 312 FFs = 1,659.8 µm²; 2,467 comb gates = 2,491.9 µm²) |
| **Maximum clock frequency (Fmax)** | Secondary | • **Lattice ECP5-85F (post-P&R STA):** **111.50 MHz** (PASS at 110 MHz)<br>• **Nangate 45nm ASIC (pre-route STA):** **~910 MHz** (comb delay 899 ps + 150 ps FF + 50 ps uncertainty = 1.099 ns)<br>• **Nangate 45nm ASIC (conservative ~25% routing derate):** **~700 MHz** |

---

## Detailed Breakdown

### Per-Call & Total Trace Latencies (Back-to-Back Tokens)

| Measurement | min | mean | median | max | Mean @ 111.5 MHz (FPGA) | Mean @ 700 MHz (45nm ASIC) |
|---|---:|---:|---:|---:|---:|---:|
| Closing token → Request (`</tool_call>` → periph req, 501 calls) | 3 cyc | **3.0 cyc** | 3 cyc | 3 cyc | **26.9 ns** | **4.3 ns** |
| Opening token → Request (`<tool_call>` → periph req, 501 calls) | 58 cyc | **68.3 cyc** | 65 cyc | 83 cyc | **612.8 ns** | **97.6 ns** |
| Opening token → Peripheral Ack (`<tool_call>` → device ack, 501 calls) | 66 cyc | **74.0 cyc** | 72 cyc | 87 cyc | **663.7 ns** | **105.7 ns** |
| Total trace processing latency (first token → last periph req, 314 traces) | 28 cyc | **189.5 cyc** | 182 cyc | 382 cyc | **1,699.5 ns** | **270.7 ns** |
| Total trace processing latency (first token → last periph ack, 314 traces) | 28 cyc | **191.8 cyc** | 183 cyc | 390 cyc | **1,719.8 ns** | **273.9 ns** |
| Warm steady-state Opening → Request (`perf_calls_only`, 200 calls) | 58 cyc | 68.6 cyc | 67 cyc | 82 cyc | 615.4 ns | 98.0 ns |
| `read_temperature` Opening → Request (143 calls) | 61 cyc | 64.6 cyc | 65 cyc | 67 cyc | 579.4 ns | 92.3 ns |
| `capture_image` Opening → Request (175 calls) | 58 cyc | 62.1 cyc | 62 cyc | 66 cyc | 557.0 ns | 88.7 ns |
| `set_motor_speed` Opening → Request (183 calls) | 68 cyc | 77.2 cyc | 78 cyc | 83 cyc | 692.4 ns | 110.3 ns |

### Token Throughput (Full Trace Processing Latency)

| Trace | Tokens | Trace Ctrl Cycles | Trace E2E Cycles | Tokens / Cycle | Tokens/s @ 111.5 MHz (FPGA) | Tokens/s @ 700 MHz (45nm ASIC) |
|---|---:|---:|---:|---:|---:|---:|
| `perf_calls_only` (200 back-to-back calls) | 4,824 | 13,525 | 13,530 | **0.357** | **39,769,020** | **249,670,980** |
| `perf_mixed` (prose + `<think>` + 40 calls) | 2,853 | 4,575 | 4,580 | **0.624** | **69,532,131** | **436,524,590** |
| Prose / `<think>` tokens (outside calls) | — | — | — | **1.000** | **111,500,000** | **700,000,000** |

### Parser Correctness vs. Spec

Tested across 14 hand-written traces + 300 randomly generated Qwen3 traces (790 total tool-call attempts), both back-to-back (`GAP=0`) and with 30% random idle cycles (`GAP=30`):

| Call Kind | Back-to-Back (`GAP=0`) | Staggered (`GAP=30`) |
|---|---:|---:|
| `valid` (dispatched with exact opcode, ID, value) | 501 / 501 | 501 / 501 |
| `aborted` (missing `</tool_call>` or interrupted) | 40 / 40 | 40 / 40 |
| `bad_json` (malformed JSON syntax) | 42 / 42 | 42 / 42 |
| `extra_arg` (unexpected/wrong-tool argument) | 64 / 64 | 64 / 64 |
| `missing_arg` (required argument omitted) | 35 / 35 | 35 / 35 |
| `not_integer` (non-integer argument value) | 45 / 45 | 45 / 45 |
| `out_of_range` (ID outside 0..255 or speed outside -32768..32767) | 29 / 29 | 29 / 29 |
| `unknown_tool` (unrecognized tool name) | 34 / 34 | 34 / 34 |
| **Total** | **790 / 790 (100.00%)** | **790 / 790 (100.00%)** |

---

## Raw Data Files in This Folder

- [hw_calls.csv](hw_calls.csv) — Per-call timestamps (`t_start`, `t_close`, `t_cmd`, `t_req`, `t_ack`) and latencies for every call across all 630 RTL simulations
- [hw_traces.csv](hw_traces.csv) — Per-trace summary (`tokens`, `stream_cycles`, `trace_ctrl_cycles`, `trace_e2e_cycles`, dispatched/dropped counts, stalls)
- [hw_summary_fpga_111mhz.md](hw_summary_fpga_111mhz.md) — `run_metrics.py` output at 111.5 MHz (Lattice ECP5-85F post-P&R Fmax)
- [hw_summary_asic_700mhz.md](hw_summary_asic_700mhz.md) — `run_metrics.py` output at 700 MHz (Nangate 45nm conservative ASIC estimate)
- [yosys_summary.md](yosys_summary.md) — Yosys Xilinx 7-series & generic 2-input gate synthesis summary
- [plot_metrics.py](plot_metrics.py) — Reproducible Matplotlib chart generator (`figures/*.png`)
