# Yosys synthesis (estimates; use Design Compiler for the reported area/Fmax)

| Design | LUTs (xc7) | FFs (xc7) | CARRY4 | 2-input gates | flip-flops | est. transistors | longest path (gate levels) |
|---|---|---|---|---|---|---|---|
| HAC core (functional ports only) | 915 | 314 | 27 | 2566 | 312 | 14386 | 73 |
| hac_top incl. all instrumentation counters | 1140 | 1130 | 141 | 4312 | 1112 | 28322 | 70 |

Gate levels are an upper bound: Yosys maps 32-bit adders as ripple-carry chains,
which DC replaces with faster adders. Fmax must come from `make fmax` (DC).
