# =============================================================================
# dc_synth.tcl -- Synopsys Design Compiler: standard-cell area + timing
# -----------------------------------------------------------------------------
# Run on CAEN from hac/hardware/hw:
#     make syn-dc                      # one run at the default period
#     make syn-dc CLK_PERIOD=1.5       # one run at 1.5 ns
#     make fmax                        # sweep the period to find Fmax
#
# SET THE LIBRARY BELOW to the standard-cell .db your class/lab uses. The
# default is the EECS 470 path on CAEN; check it exists:
#     ls /afs/umich.edu/class/eecs470/lib/synopsys/
# Any .db works (SAED32/SAED90, NanGate45, ...). Report which one you used.
# =============================================================================
set LIB_DB     [expr {[info exists ::env(LIB_DB)] ? $::env(LIB_DB) : \
                  "/afs/umich.edu/class/eecs470/lib/synopsys/lec25dscc25_TT.db"}]
set PERIOD     [expr {[info exists ::env(CLK_PERIOD)] ? $::env(CLK_PERIOD) : 2.0}]
set TOP        [expr {[info exists ::env(TOP)] ? $::env(TOP) : "hac_core_wrap"}]
set OUT        [expr {[info exists ::env(OUT)] ? $::env(OUT) : "build/syn/dc_${TOP}_${PERIOD}"}]

file mkdir $OUT
set target_library $LIB_DB
set link_library   [list * $LIB_DB]

# ---- read the real RTL (DC reads SystemVerilog packages/structs natively) ----
set RTL {rtl/hac_pkg.sv rtl/token_rom.sv rtl/token_detokenizer.sv
         rtl/json_tool_parser.sv rtl/cmd_dispatcher.sv rtl/hac_top.sv
         syn/hac_core_wrap.sv}
analyze -format sverilog $RTL
elaborate $TOP
current_design $TOP
link
uniquify

# ---- constraints ----
create_clock -name clk -period $PERIOD [get_ports clk]
set_clock_uncertainty 0.05 [get_clocks clk]
set_input_delay  0.0 -clock clk [remove_from_collection [all_inputs] [get_ports {clk rst_n}]]
set_output_delay 0.0 -clock clk [all_outputs]
set_false_path -from [get_ports rst_n]
set_fix_multiple_port_nets -all -buffer_constants

# ---- compile ----
compile_ultra -no_autoungroup

# ---- reports ----
report_area  -hierarchy                > $OUT/area.rpt
report_timing -max_paths 5 -nets       > $OUT/timing.rpt
report_qor                             > $OUT/qor.rpt
report_reference -hierarchy            > $OUT/cells.rpt
report_power                           > $OUT/power.rpt
write -format verilog -hierarchy -output $OUT/${TOP}_netlist.v

# one-line summary for the sweep script
set slack [get_attribute [get_timing_paths -max_paths 1] slack]
set area  [get_attribute [current_design] area]
set fh [open $OUT/summary.txt w]
puts $fh "top=$TOP period_ns=$PERIOD slack_ns=$slack area=$area lib=$LIB_DB"
close $fh
puts "SUMMARY top=$TOP period_ns=$PERIOD slack_ns=$slack area=$area"
exit
