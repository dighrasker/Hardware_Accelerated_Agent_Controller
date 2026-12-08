# HAC hardware metrics (RTL simulation)

Runs: 630 simulations (14 hand-written + 300 random traces, each back-to-back and with 30% random token gaps; 2 perf traces). Testbench errors: 0.
Latency = clock cycles, back-to-back tokens, peripheral latency excluded (stop = first cycle of the peripheral request). Converted at Fmax = 112 MHz.

| Metric | min / mean / median / max |
|---|---|
| 1. Tool-call latency (`<tool_call>` → periph request) | 58 / 68.3 / 65 / 83 cycles = 612.8 ns mean |
| 2. Dispatch latency (`</tool_call>` → periph request) | 3 / 3.0 / 3 / 3 cycles = 26.9 ns mean |
| `<tool_call>` → peripheral ack (incl. device latency) | 66 / 74.0 / 72 / 87 cycles |
| 1. warm (perf_calls_only: 200 calls back to back) | 58 / 68.6 / 67 / 82 cycles |
| tool-call latency, read_temperature (143 calls) | 61 / 64.6 / 65 / 67 cycles |
| tool-call latency, capture_image (175 calls) | 58 / 62.1 / 62 / 66 cycles |
| tool-call latency, set_motor_speed (183 calls) | 68 / 77.2 / 78 / 83 cycles |

**3. Token throughput** (back-to-back, no stalls)

| Trace | tokens | cycles | tokens/cycle | tokens/s @ Fmax |
|---|---|---|---|---|
| perf_calls_only | 4824 | 13524 | 0.357 | 39,771,961 |
| perf_mixed | 2853 | 4574 | 0.624 | 69,547,333 |
| prose / think tokens (outside calls) | — | — | 1.000 (discarded the cycle they arrive) | 111,500,000 |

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
