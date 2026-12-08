# Software baseline metrics (gem5, TimingSimpleCPU @ 2.0 GHz)

| Metric | min / mean / median / max |
|---|---|
| 1. Tool-call latency (`<tool_call>` → dispatch) | 26554 / 32601.4 / 28384 / 67992 ns (gem5) |
| 2. Dispatch latency (`</tool_call>` → dispatch) | 21801 / 26478.9 / 23148 / 57343 ns (gem5) |
| 1. warm (perf_calls_only) | n/a |
| 2. warm (perf_calls_only) | n/a |
| 1. in CPU cycles | 53108 / 65202.8 / 56767 / 135984 cycles |
| 2. in CPU cycles | 43602 / 52957.9 / 46296 / 114686 cycles |
| 1. warm, in CPU cycles | n/a |
| 2. warm, in CPU cycles | n/a |

**3. Throughput**

| Trace | tokens | time | tokens/s |
|---|---|---|---|
| a_back_to_back_10 | 232 | 375,346 ns | 618,096 |
| a_back_to_back_2 | 40 | 106,961 ns | 373,968 |
| a_back_to_back_50 | 1160 | 1,650,729 ns | 702,720 |
| a_density_25 | 5000 | 1,214,051 ns | 4,118,443 |
| a_density_5 | 5000 | 613,672 ns | 8,147,675 |
| a_density_50 | 5000 | 1,963,686 ns | 2,546,232 |
| a_spaced_10 | 682 | 411,136 ns | 1,658,818 |
| a_spaced_50 | 3610 | 1,851,050 ns | 1,950,244 |
| b_fake_call_inside_think | 47 | 5,761 ns | 8,158,306 |
| b_multiple_think_blocks | 572 | 185,873 ns | 3,077,370 |
| b_think_long | 1022 | 147,735 ns | 6,917,792 |
| b_think_short | 122 | 81,566 ns | 1,495,721 |
| b_think_then_real_call | 42 | 74,241 ns | 565,725 |
| b_unclosed_think | 71 | 7,536 ns | 9,421,444 |
| d_missing_argument_recovery | 44 | 109,661 ns | 401,237 |
| d_missing_close_recovery | 39 | 77,719 ns | 501,808 |
| d_mixed_stress | 380 | 688,283 ns | 552,098 |
| d_multiple_invalid | 94 | 237,687 ns | 395,478 |
| d_unknown_tool_recovery | 35 | 101,712 ns | 344,109 |
| d_valid_invalid_valid | 54 | 155,846 ns | 346,496 |

**4. Correctness vs. spec**: 243/243 = 100.00%  (calls the SW captured that the spec doesn't count: 5)

| Call kind | correct / total |
|---|---|
| aborted | 1/1 |
| bad_json | 7/7 |
| missing_arg | 4/4 |
| unknown_tool | 7/7 |
| valid | 224/224 |
