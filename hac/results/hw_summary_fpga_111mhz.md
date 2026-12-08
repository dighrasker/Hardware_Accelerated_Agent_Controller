# HAC hardware metrics (RTL simulation)

Runs: 630 simulations (14 hand-written + 300 random traces, each back-to-back and with 30% random token gaps; 2 perf traces). Testbench errors: 0.
Pipelined overlapping calls verified (no timer reset): 394 calls started before previous ack (375 before previous peripheral request); RTL counters matched monitors on all runs.
Latency = clock cycles, back-to-back tokens. Converted at Fmax = 111.5 MHz.

| Metric | min / mean / median / max |
|---|---|
| Closing token → Request latency (`</tool_call>` → periph req) | 3 / 3.0 / 3 / 3 cycles = 26.9 ns mean |
| Opening token → Request latency (`<tool_call>` → periph req) | 58 / 68.3 / 65 / 83 cycles = 612.8 ns mean |
| Opening token → Peripheral Ack (`<tool_call>` → end of device processing) | 66 / 74.0 / 72 / 87 cycles = 663.7 ns mean |
| Total trace processing latency (first token → last periph req, 314 traces) | 28 / 189.5 / 182 / 382 cycles = 1699.5 ns mean |
| Total trace processing latency (first token → last periph ack, 314 traces) | 28 / 191.8 / 183 / 390 cycles = 1719.8 ns mean |
| Opening token → Request (warm, perf_calls_only: 200 calls back to back) | 58 / 68.6 / 67 / 82 cycles = 615.4 ns mean |
| Opening token → Request, read_temperature (143 calls) | 61 / 64.6 / 65 / 67 cycles |
| Opening token → Request, capture_image (175 calls) | 58 / 62.1 / 62 / 66 cycles |
| Opening token → Request, set_motor_speed (183 calls) | 68 / 77.2 / 78 / 83 cycles |

**Token throughput** (back-to-back, full trace processing latency `trace_ctrl_cycles`)

| Trace | tokens | trace ctrl cycles | trace e2e cycles | tokens/cycle | tokens/s @ Fmax |
|---|---|---|---|---|---|
| perf_calls_only | 4824 | 13525 | 13530 | 0.357 | 39,769,020 |
| perf_mixed | 2853 | 4575 | 4580 | 0.624 | 69,532,131 |
| prose / think tokens (outside calls) | — | — | — | 1.000 (discarded the cycle they arrive) | 111,500,000 |

**4. Parser correctness vs. spec**: 790/790 = 100.00% (should-dispatch 501/501, should-drop 289/289; hand-written + random traces). Same traces re-run with 30% random token gaps: 790/790 correct.

| Call kind | correct / total |
|---|---|
| aborted | 40/40 |
| bad_json | 42/42 |
| extra_arg | 64/64 |
| missing_arg | 35/35 |
| not_integer | 45/45 |
| out_of_range | 29/29 |
| unknown_tool | 34/34 |
| valid | 501/501 |
