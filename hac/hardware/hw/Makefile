# HAC frontend build + regression
#   make rom                       regenerate token_rom.sv / hac_token_rom.h / token_rom.json
#   make gold                      regenerate expected beat files from the traces
#   make sim  T=single_motor       run one trace (add GAP=40 BP=40 SEED=3 for stress)
#   make regress                   every trace x 4 timing modes x 3 seeds
#   SIM=vcs make regress           use Synopsys VCS instead of Verilator
#   make rom TOKENIZER=path/to/tokenizer.json   (recommended for the final build)

SIM       ?= verilator
T         ?= single_temperature
GAP       ?= 0
BP        ?= 0
SEED      ?= 1
PY        := python3 -I

RTL   := rtl/hac_pkg.sv rtl/token_rom.sv rtl/token_detokenizer.sv
TB    := tb/tb_frontend.sv
MEMS  := $(wildcard traces/*.mem)
NAMES := $(basename $(notdir $(MEMS)))
GOLDS := $(addprefix build/gold/,$(addsuffix .gold,$(NAMES)))
SIMV  := build/simv

.PHONY: rom gold sim regress clean

rom:
	$(PY) scripts/gen_token_rom.py $(if $(TOKENIZER),--tokenizer $(TOKENIZER))

build/token_rom.json: scripts/gen_token_rom.py
	$(PY) scripts/gen_token_rom.py $(if $(TOKENIZER),--tokenizer $(TOKENIZER))

build/gold/%.gold: traces/%.mem build/token_rom.json scripts/frontend_golden.py
	@mkdir -p build/gold
	$(PY) scripts/frontend_golden.py $< -o $@

gold: $(GOLDS)

ifeq ($(SIM),vcs)
$(SIMV): $(RTL) $(TB)
	vcs -full64 -sverilog -timescale=1ns/1ps -debug_access+all -Mdir=build/csrc -o $@ $(RTL) $(TB)
else
$(SIMV): $(RTL) $(TB)
	verilator --binary --timing -Wno-fatal -Wno-lint -Wno-style -j 4 \
	  --top-module tb_frontend -Mdir build/obj -o ../simv $(RTL) $(TB)
endif

sim: $(SIMV) build/gold/$(T).gold
	$(SIMV) +TRACE=traces/$(T).mem +GOLD=build/gold/$(T).gold +GAP=$(GAP) +BP=$(BP) +SEED=$(SEED)

regress: $(SIMV) $(GOLDS)
	@pass=0; fail=0; \
	for n in $(NAMES); do for cfg in "0 0" "50 0" "0 60" "40 40"; do set -- $$cfg; \
	  for s in 1 2 3; do \
	    if $(SIMV) +TRACE=traces/$$n.mem +GOLD=build/gold/$$n.gold +GAP=$$1 +BP=$$2 +SEED=$$s \
	         | grep -q "\[TB\] PASS"; then pass=$$((pass+1)); \
	    else fail=$$((fail+1)); echo "FAIL $$n GAP=$$1 BP=$$2 SEED=$$s"; fi; \
	  done; done; done; \
	echo "regress: $$pass passed, $$fail failed"; [ $$fail -eq 0 ]

clean:
	rm -rf build/obj build/csrc build/simv* build/gold
