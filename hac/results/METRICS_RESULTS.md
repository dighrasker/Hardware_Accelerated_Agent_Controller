# Hardware Agent Controller (HAC) — Evaluation Metrics Report

All 6 evaluation metrics measured locally using open-source EDA tools (no CAEN licenses required):
- **RTL Simulation (Metrics 1–4):** Verilator 5.055 (`tb_hac.sv`, 630 simulations across 14 hand-written + 300 random + 2 performance traces, 0 testbench errors).
- **FPGA Synthesis & Place-and-Route (Metrics 5 & 6):** Yosys 0.71 + `nextpnr-ecp5` targeting Lattice ECP5-85F (40nm edge FPGA, speed grade 8, post-routing static timing analysis) and Yosys `synth_xilinx` (Xilinx 7-series LUT/FF estimate).
- **ASIC Standard-Cell Synthesis (Metrics 5 & 6):** Yosys 0.71 + ABC mapped to the **Nangate 45nm Open Cell Library** (`NangateOpenCellLibrary_typical.lib`, 1.1V, 25°C, typical corner).
- **Equivalence Verification:** `syn-check` confirmed **IDENTICAL RESULTS** across all 630 simulations between the original SystemVerilog RTL and the Yosys synthesis copy (`build/syn_src/`).

---

## Summary Table (All 6 Metrics)

| # | Metric | Priority | Measured Result |
|---|---|---|---|
| **1** | **Tool-call latency** (`<tool_call>` → peripheral req) | Primary | **58 / 68.3 / 65 / 83 cycles** (min / mean / median / max)<br>• **612.8 ns** mean @ 111.5 MHz (ECP5 FPGA)<br>• **97.6 ns** mean @ 700 MHz (45nm ASIC est.) |
| **2** | **Dispatch latency** (`</tool_call>` → peripheral req) | Primary | **3 / 3.0 / 3 / 3 cycles** (deterministic)<br>• **26.9 ns** @ 111.5 MHz (ECP5 FPGA)<br>• **4.3 ns** @ 700 MHz (45nm ASIC est.) |
| **3** | **Token throughput** (max sustainable, back-to-back) | Primary | • `perf_calls_only` (200 calls): **0.357 tok/cyc** → **39.8M tok/s** (FPGA) / **249.7M tok/s** (ASIC)<br>• `perf_mixed` (prose + think + 40 calls): **0.624 tok/cyc** → **69.5M tok/s** (FPGA) / **436.6M tok/s** (ASIC)<br>• Prose / `<think>` tokens: **1.000 tok/cyc** → **111.5M tok/s** (FPGA) / **700.0M tok/s** (ASIC) |
| **4** | **Parser correctness** (vs. formal Python spec) | Primary | **790 / 790 = 100.00%** (501/501 should-dispatch, 289/289 should-drop)<br>**790 / 790 = 100.00%** under 30% random inter-token gaps |
| **5** | **Hardware area** (`hac_core_wrap`, functional core) | Secondary | • **Xilinx 7-series (Yosys):** **915 LUTs**, **314 FFs**, 27 CARRY4<br>• **Lattice ECP5-85F (P&R):** **1,287 LUT4s (1.54%)**, **313 FFs (0.37%)**, 0 BRAM, 0 DSP<br>• **Nangate 45nm ASIC:** **4,151.7 µm²** (2,779 cells; 312 FFs = 1,659.8 µm²; 2,467 comb gates = 2,491.9 µm²) |
| **6** | **Maximum clock frequency (Fmax)** | Secondary | • **Lattice ECP5-85F (post-P&R STA):** **111.50 MHz** (PASS at 110 MHz)<br>• **Nangate 45nm ASIC (pre-route STA):** **~910 MHz** (comb delay 899 ps + 150 ps FF clk-to-Q/setup + 50 ps uncertainty = 1.099 ns)<br>• **Nangate 45nm ASIC (conservative ~25% routing derate):** **~700 MHz** |

---

## Detailed Breakdown

### Metrics 1 & 2: Latency Breakdown (Back-to-Back Tokens, Peripheral Latency Excluded)

| Measurement | min | mean | median | max | Mean @ 111.5 MHz (FPGA) | Mean @ 700 MHz (45nm ASIC) |
|---|---:|---:|---:|---:|---:|---:|
| Tool-call latency (`<tool_call>` → periph req, 501 calls) | 58 cyc | **68.3 cyc** | 65 cyc | 83 cyc | **612.8 ns** | **97.6 ns** |
| Dispatch latency (`</tool_call>` → periph req, 501 calls) | 3 cyc | **3.0 cyc** | 3 cyc | 3 cyc | **26.9 ns** | **4.3 ns** |
| End-to-end incl. peripheral ack (501 calls) | 66 cyc | 74.0 cyc | 72 cyc | 87 cyc | 663.7 ns | 105.7 ns |
| Warm steady-state (`perf_calls_only`, 200 calls) | 58 cyc | 68.6 cyc | 67 cyc | 82 cyc | 615.2 ns | 98.0 ns |
| `read_temperature` (143 calls) | 61 cyc | 64.6 cyc | 65 cyc | 67 cyc | 579.4 ns | 92.3 ns |
| `capture_image` (175 calls) | 58 cyc | 62.1 cyc | 62 cyc | 66 cyc | 557.0 ns | 88.7 ns |
| `set_motor_speed` (183 calls) | 68 cyc | 77.2 cyc | 78 cyc | 83 cyc | 692.4 ns | 110.3 ns |

### Metric 3: Token Throughput

| Trace | Tokens | Cycles | Tokens / Cycle | Tokens/s @ 111.5 MHz (FPGA) | Tokens/s @ 700 MHz (45nm ASIC) |
|---|---:|---:|---:|---:|---:|
| `perf_calls_only` (200 back-to-back calls) | 4,824 | 13,524 | **0.357** | **39,771,961** | **249,689,441** |
| `perf_mixed` (prose + `<think>` + 40 calls) | 2,853 | 4,574 | **0.624** | **69,547,333** | **436,620,026** |
| Prose / `<think>` tokens (outside calls) | — | — | **1.000** | **111,500,000** | **700,000,000** |

### Metric 4: Parser Correctness vs. Spec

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

### Metrics 5 & 6: Area and Clock Frequency Comparison

| Target / Tool | Design | Area / Resources | Critical Path / Fmax |
|---|---|---|---|
| **Lattice ECP5-85F** (Yosys + `nextpnr-ecp5`, post-P&R) | `hac_core_wrap` | **1,287 LUT4s** (1.54%), **313 FFs** (0.37%), 0 BRAM, 0 DSP | **111.50 MHz** (8.97 ns routed period; PASS @ 110 MHz) |
| **Xilinx 7-series** (Yosys `synth_xilinx`) | `hac_core_wrap` | **915 LUTs**, **314 FFs**, 27 CARRY4 | — *(synthesis estimate only)* |
| **Xilinx 7-series** (Yosys `synth_xilinx`) | `hac_top` (with counters) | 1,140 LUTs, 1,130 FFs, 141 CARRY4 | — *(synthesis estimate only)* |
| **Nangate 45nm ASIC** (Yosys + ABC, `-D 900 ps`) | `hac_core_wrap` | **4,151.73 µm²** (2,779 cells: 312 FFs, 2,467 comb gates) | **899.0 ps** comb delay → **~910 MHz** pre-route / **~700 MHz** derated |
| **Nangate 45nm ASIC** (Yosys + ABC, `-D 1000 ps`) | `hac_core_wrap` | **4,040.81 µm²** (2,779 cells: 312 FFs, 2,467 comb gates) | **996.5 ps** comb delay |
| **Nangate 45nm ASIC** (Yosys + ABC, `-D 1000 ps`) | `hac_top` (with counters) | 11,795.77 µm² (7,218 cells: 1,112 FFs, 6,106 comb gates) | 1,022.8 ps comb delay |

---

## Raw Data Files in This Folder

- [hw_calls.csv](hw_calls.csv) — Per-call timestamps (`t_start`, `t_close`, `t_cmd`, `t_req`, `t_ack`) and latencies for every call across all 630 RTL simulations
- [hw_traces.csv](hw_traces.csv) — Per-trace summary (tokens, stream cycles, dispatched/dropped counts, stalls)
- [hw_summary_fpga_111mhz.md](hw_summary_fpga_111mhz.md) — `run_metrics.py` output at 111.5 MHz (Lattice ECP5-85F post-P&R Fmax)
- [hw_summary_asic_700mhz.md](hw_summary_asic_700mhz.md) — `run_metrics.py` output at 700 MHz (Nangate 45nm conservative ASIC estimate)
- [yosys_summary.md](yosys_summary.md) — Yosys Xilinx 7-series & generic 2-input gate synthesis summary
