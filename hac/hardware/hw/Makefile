# =============================================================================
# HAC hardware: build, verify, measure, synthesize
# Run from hac/hardware/hw. SIM=vcs uses Synopsys VCS (CAEN); default Verilator.
# -----------------------------------------------------------------------------
# Full system (frontend + parser + dispatcher + peripherals, tb_hac):
#   make sim                      every hand-written trace, PASS/FAIL per trace
#   make sim T=multiple_calls     one trace   (add GAP=30 for random token gaps)
#   make waves T=multiple_calls   one trace + hac_waves.vcd
#   make regress                  = make metrics (all 314 traces, both modes)
#
# Metrics (see ../../METRICS.md):
#   make metrics                  metrics 1-4 -> build/metrics/hw_summary.md
#   make metrics FMAX_MHZ=<f>     ...also in ns and tokens/s
#   make syn-check                proves the Yosys copy of the RTL is equivalent
#   make syn-yosys                metric 5 estimate (FPGA LUT/FF, gate count)
#   make syn-dc                   metric 5 with Design Compiler (CAEN)
#   make fmax                     metric 6: Design Compiler clock sweep (CAEN)
#
# Traces:
#   make traces                   regenerate 300 random + 2 perf traces
#   make expect                   regenerate .expect for traces/*.mem
#   make trace NAME=x TEXT='<tool_call>\n{...}\n</tool_call><|im_end|>'
#   make rom                      rebuild the token ROM from tokenizer.json
#
# Frontend only (tb_frontend):
#   make sim_fe T=single_motor    one trace
#   make regress_fe               full frontend stress matrix
# =============================================================================
SIM       ?= verilator
TOKENIZER ?= ../../tokenizer/tokenizer.json
T         ?=
GAP       ?= 0
BP        ?= 0
SEED      ?= 1
NTRACES   ?= 300
FMAX_MHZ  ?=
PY        := python3 -I

# Source lists (hac_pkg.sv MUST be first)
PKG        := rtl/hac_pkg.sv
FE_RTL     := rtl/token_rom.sv rtl/token_detokenizer.sv
BE_RTL     := rtl/json_tool_parser.sv rtl/cmd_dispatcher.sv rtl/hac_top.sv
PERIPH_SIM := sim/sim_peripherals.sv
FULL_RTL   := $(PKG) $(FE_RTL) $(BE_RTL) $(PERIPH_SIM)

MEMS  := $(wildcard traces/*.mem)
NAMES := $(basename $(notdir $(MEMS)))
GOLDS := $(addprefix build/gold/,$(addsuffix .gold,$(NAMES)))

SIMV    := build/simv
SIMV_FE := build/simv_fe

.PHONY: all sim waves regress metrics sim_fe regress_fe rom gold traces expect trace \
        syn-yosys syn-check syn-dc fmax clean

all: sim

# ----------------------------------------------------------------- simulators
ifeq ($(SIM),vcs)
VCS := vcs -full64 -sverilog -timescale=1ns/1ps -debug_access+all
$(SIMV): $(FULL_RTL) tb/tb_hac.sv
	@mkdir -p build
	$(VCS) -Mdir=build/csrc -o $@ $^
$(SIMV_FE): $(PKG) $(FE_RTL) tb/tb_frontend.sv
	@mkdir -p build
	$(VCS) -Mdir=build/csrc_fe -o $@ $^
else
VL := verilator --binary --timing --timescale 1ns/1ps -Wno-fatal -Wno-lint -Wno-style -j 0
$(SIMV): $(FULL_RTL) tb/tb_hac.sv
	@mkdir -p build
	$(VL) --trace --top-module tb_hac -Mdir build/obj -o ../simv $^
$(SIMV_FE): $(PKG) $(FE_RTL) tb/tb_frontend.sv
	@mkdir -p build
	$(VL) --top-module tb_frontend -Mdir build/obj_fe -o ../simv_fe $^
endif

# ----------------------------------------------------------------- full system
sim: $(SIMV)
ifeq ($(T),)
	@pass=0; fail=0; for n in $(NAMES); do \
	  r=$$($(SIMV) +TRACE=traces/$$n.mem +EXPECT=traces/$$n.expect +GAP=$(GAP) +SEED=$(SEED) | grep "RESULT"); \
	  g=$$(echo "$$r" | sed -n 's/.*graded=\([0-9]*\).*/\1/p'); \
	  c=$$(echo "$$r" | sed -n 's/.*correct=\([0-9]*\).*/\1/p'); \
	  e=$$(echo "$$r" | sed -n 's/.*tb_errors=\([0-9]*\).*/\1/p'); \
	  if [ "$$g" = "$$c" ] && [ "$$e" = "0" ]; then pass=$$((pass+1)); echo "PASS $$n ($$c/$$g calls)"; \
	  else fail=$$((fail+1)); echo "FAIL $$n: $$r"; fi; \
	done; echo "sim: $$pass passed, $$fail failed"; [ $$fail -eq 0 ]
else
	$(SIMV) +TRACE=traces/$(T).mem +EXPECT=traces/$(T).expect +GAP=$(GAP) +SEED=$(SEED)
endif

waves: $(SIMV)
	$(SIMV) +TRACE=traces/$(or $(T),multiple_calls).mem \
	  +EXPECT=traces/$(or $(T),multiple_calls).expect +GAP=$(GAP) +VCD

metrics: $(SIMV)
	$(PY) scripts/run_metrics.py --simv $(SIMV) $(if $(FMAX_MHZ),--fmax-mhz $(FMAX_MHZ))

regress: metrics

# ----------------------------------------------------------------- frontend only
build/gold/%.gold: traces/%.mem scripts/frontend_golden.py
	@mkdir -p build/gold
	$(PY) scripts/frontend_golden.py $< -o $@

gold: $(GOLDS)

sim_fe: $(SIMV_FE) build/gold/$(or $(T),single_temperature).gold
	$(SIMV_FE) +TRACE=traces/$(or $(T),single_temperature).mem \
	  +GOLD=build/gold/$(or $(T),single_temperature).gold +GAP=$(GAP) +BP=$(BP) +SEED=$(SEED)

regress_fe: $(SIMV_FE) $(GOLDS)
	@pass=0; fail=0; \
	for n in $(NAMES); do for cfg in "0 0" "50 0" "0 60" "40 40"; do set -- $$cfg; \
	  for s in 1 2 3; do \
	    if $(SIMV_FE) +TRACE=traces/$$n.mem +GOLD=build/gold/$$n.gold +GAP=$$1 +BP=$$2 +SEED=$$s \
	         | grep -q "\[TB\] PASS"; then pass=$$((pass+1)); \
	    else fail=$$((fail+1)); echo "FAIL $$n GAP=$$1 BP=$$2 SEED=$$s"; fi; \
	  done; done; done; \
	echo "regress_fe: $$pass passed, $$fail failed"; [ $$fail -eq 0 ]

# ----------------------------------------------------------------- traces / ROM
rom:
	$(PY) scripts/gen_token_rom.py --tokenizer $(TOKENIZER)
	rm -rf build/gold

traces:
	$(PY) scripts/gen_random_traces.py --tokenizer $(TOKENIZER) -n $(NTRACES) --seed $(SEED)

expect:
	$(PY) scripts/expected_calls.py --tokenizer $(TOKENIZER) traces/*.mem

trace:
	$(PY) scripts/make_trace.py --tokenizer $(TOKENIZER) -o traces/$(NAME) '$(TEXT)'
	$(PY) scripts/expected_calls.py --tokenizer $(TOKENIZER) traces/$(NAME).mem

# ----------------------------------------------------------------- synthesis
syn-yosys:
	$(PY) syn/prep_yosys_src.py
	@mkdir -p build/syn
	@for top in hac_core_wrap hac_top; do \
	  sed "s/\$$TOP/$$top/g" syn/yosys_fpga.ys  > build/syn/fpga_$$top.ys;  yosys -q -s build/syn/fpga_$$top.ys; \
	  sed "s/\$$TOP/$$top/g" syn/yosys_gates.ys > build/syn/gates_$$top.ys; yosys -q -s build/syn/gates_$$top.ys; \
	done
	$(PY) syn/yosys_summary.py

syn-check: $(SIMV)
	$(PY) syn/prep_yosys_src.py
	@mkdir -p build/syn
	verilator --binary --timing --timescale 1ns/1ps -Wno-fatal -Wno-lint -Wno-style -j 0 \
	  --top-module tb_hac -Mdir build/obj_syncopy -o ../simv_syncopy \
	  build/syn_src/hac_pkg.sv build/syn_src/token_rom.sv build/syn_src/token_detokenizer.sv \
	  build/syn_src/json_tool_parser.sv build/syn_src/cmd_dispatcher.sv build/syn_src/hac_top.sv \
	  $(PERIPH_SIM) tb/tb_hac.sv
	$(PY) scripts/run_metrics.py --simv $(SIMV) > build/syn/ref_summary.txt
	$(PY) scripts/run_metrics.py --simv build/simv_syncopy > build/syn/syncopy_summary.txt
	@diff build/syn/ref_summary.txt build/syn/syncopy_summary.txt && echo "IDENTICAL RESULTS"

syn-dc:
	@mkdir -p build/syn
	dc_shell -f syn/dc_synth.tcl | tee build/syn/dc.log

fmax:
	bash syn/fmax_sweep.sh

clean:
	rm -rf build/obj* build/csrc* build/simv* build/gold build/syn build/syn_src build/metrics hac_waves.vcd
