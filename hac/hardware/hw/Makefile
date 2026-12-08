# =============================================================================
# HAC Full-System & Frontend Build / Regression Makefile
# -----------------------------------------------------------------------------
# Full-System (Frontend + Backend + Peripherals):
#   make sim                          run all 11 traces in tb_hac (Verilator)
#   SIM=vcs make sim                  run all 11 traces in tb_hac (Synopsys VCS)
#   make waves                        compile & open waveforms (Verilator/VCS)
#
# Frontend-Only Regression (Partner's Unit TB):
#   make rom                          regenerate token_rom.sv / hac_token_rom.h
#   make gold                         regenerate expected .gold beat files
#   make sim_fe T=single_motor        run one trace on tb_frontend
#   make regress_fe                   run full frontend stress matrix
# =============================================================================

SIM       ?= verilator
T         ?= single_temperature
GAP       ?= 0
BP        ?= 0
SEED      ?= 1
PY        := python3 -I

# -----------------------------------------------------------------------------
# Source File Lists (Order matters: hac_pkg.sv MUST be first)
# -----------------------------------------------------------------------------
PKG        := rtl/hac_pkg.sv
FE_RTL     := rtl/token_rom.sv rtl/token_detokenizer.sv
BE_RTL     := rtl/json_tool_parser.sv rtl/cmd_dispatcher.sv rtl/hac_top.sv
PERIPH_SIM := sim/sim_peripherals.sv

FULL_RTL   := $(PKG) $(FE_RTL) $(BE_RTL) $(PERIPH_SIM)
FULL_TB    := tb/tb_hac.sv

FE_ONLY_RTL := $(PKG) $(FE_RTL)
FE_TB       := tb/tb_frontend.sv

MEMS       := $(wildcard traces/*.mem)
NAMES      := $(basename $(notdir $(MEMS)))
GOLDS      := $(addprefix build/gold/,$(addsuffix .gold,$(NAMES)))

SIMV       := build/simv
SIMV_FE    := build/simv_fe

.PHONY: all sim regress sim_fe regress_fe rom gold clean

all: sim

# -----------------------------------------------------------------------------
# 1. Full-System Simulation (tb_hac: Token -> Parser -> Dispatcher -> Peripherals)
# -----------------------------------------------------------------------------
ifeq ($(SIM),vcs)
$(SIMV): $(FULL_RTL) $(FULL_TB)
	@mkdir -p build
	vcs -full64 -sverilog -timescale=1ns/1ps -debug_access+all \
	    -Mdir=build/csrc -o $@ $(FULL_RTL) $(FULL_TB)
else
$(SIMV): $(FULL_RTL) $(FULL_TB)
	@mkdir -p build
	verilator --binary --timing --trace --timescale 1ns/1ps \
	    -Wno-fatal -Wno-lint -Wno-style -j 4 \
	    --top-module tb_hac -Mdir build/obj -o ../simv $(FULL_RTL) $(FULL_TB)
endif

# Runs the complete 11-trace self-checking suite + prints cycle latency table
sim: $(SIMV)
	$(SIMV)

# Alias so `make regress` works seamlessly for full-system verification
regress: sim

# -----------------------------------------------------------------------------
# 2. Frontend Token ROM & Golden Generator (Partner's Scripts)
# -----------------------------------------------------------------------------
rom:
	$(PY) scripts/gen_token_rom.py $(if $(TOKENIZER),--tokenizer $(TOKENIZER))

build/token_rom.json: scripts/gen_token_rom.py
	$(PY) scripts/gen_token_rom.py $(if $(TOKENIZER),--tokenizer $(TOKENIZER))

build/gold/%.gold: traces/%.mem build/token_rom.json scripts/frontend_golden.py
	@mkdir -p build/gold
	$(PY) scripts/frontend_golden.py $< -o $@

gold: $(GOLDS)

# -----------------------------------------------------------------------------
# 3. Frontend-Only Unit Simulation & Stress Regression (tb_frontend)
# -----------------------------------------------------------------------------
ifeq ($(SIM),vcs)
$(SIMV_FE): $(FE_ONLY_RTL) $(FE_TB)
	@mkdir -p build
	vcs -full64 -sverilog -timescale=1ns/1ps -debug_access+all \
	    -Mdir=build/csrc_fe -o $@ $(FE_ONLY_RTL) $(FE_TB)
else
$(SIMV_FE): $(FE_ONLY_RTL) $(FE_TB)
	@mkdir -p build
	verilator --binary --timing -Wno-fatal -Wno-lint -Wno-style -j 4 \
	    --top-module tb_frontend -Mdir build/obj_fe -o ../simv_fe $(FE_ONLY_RTL) $(FE_TB)
endif

sim_fe: $(SIMV_FE) build/gold/$(T).gold
	$(SIMV_FE) +TRACE=traces/$(T).mem +GOLD=build/gold/$(T).gold +GAP=$(GAP) +BP=$(BP) +SEED=$(SEED)

regress_fe: $(SIMV_FE) $(GOLDS)
	@pass=0; fail=0; \
	for n in $(NAMES); do for cfg in "0 0" "50 0" "0 60" "40 40"; do set -- $$cfg; \
	  for s in 1 2 3; do \
	    if $(SIMV_FE) +TRACE=traces/$$n.mem +GOLD=build/gold/$$n.gold +GAP=$$1 +BP=$$2 +SEED=$$s \
	         | grep -q "\[TB\] PASS"; then pass=$$((pass+1)); \
	    else fail=$$((fail+1)); echo "FAIL $$n GAP=$$1 BP=$$2 SEED=$$s"; fi; \
	  done; done; done; \
	echo "regress_fe: $$pass passed, $$fail failed"; [ $$fail -eq 0 ]

# -----------------------------------------------------------------------------
# 4. Cleanup
# -----------------------------------------------------------------------------
clean:
	rm -rf build/obj build/obj_fe build/csrc build/csrc_fe build/simv* build/gold hac_waves.vcd