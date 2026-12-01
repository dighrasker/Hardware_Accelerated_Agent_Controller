// =============================================================================
// tb_frontend.sv -- self-checking testbench for token_detokenizer
// -----------------------------------------------------------------------------
// Plusargs:
//   +TRACE=<file.mem>   token IDs, one hex value per line (required)
//   +GOLD=<file.gold>   expected beats from scripts/frontend_golden.py
//   +GAP=<0..99>        % chance of an idle cycle before each token
//                       (models the LLM generating tokens slowly)
//   +BP=<0..99>         % chance beat_ready is low on a cycle
//                       (models the parser stalling)
//   +SEED=<n>           random seed
//
// Inputs are driven on the falling edge and handshakes are decided just
// before the rising edge, so there are no TB/DUT races in VCS or Verilator.
// =============================================================================
`timescale 1ns/1ps

module tb_frontend;
  import hac_pkg::*;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  // DUT signals
  logic               tok_valid = 1'b0;
  logic               tok_ready;
  logic [TOKEN_W-1:0] tok_id = '0;
  logic               beat_valid;
  logic               beat_ready = 1'b0;
  hac_beat_t          beat;
  logic               call_start, in_tool_call, in_think;
  logic [31:0]        cnt_tokens, cnt_call_tokens, cnt_unknown, cnt_aborts, cnt_stall;

  token_detokenizer dut (.*);

  // ---------------------------------------------------------------------------
  // Config + trace loading
  // ---------------------------------------------------------------------------
  string       trace_f, gold_f;
  int          gap_pct = 0, bp_pct = 0, seed = 1;
  logic [31:0] toks[$];
  int          gfd = 0;
  int          errors = 0, nbeats = 0;
  longint      cycle = 0;
  bit          driver_done = 1'b0;

  always @(posedge clk) cycle <= cycle + 1;

  initial begin
    int fd, r;
    logic [31:0] v;
    if (!$value$plusargs("TRACE=%s", trace_f)) $fatal(1, "need +TRACE=<file.mem>");
    void'($value$plusargs("GOLD=%s", gold_f));
    void'($value$plusargs("GAP=%d", gap_pct));
    void'($value$plusargs("BP=%d", bp_pct));
    void'($value$plusargs("SEED=%d", seed));
    void'($urandom(seed));

    fd = $fopen(trace_f, "r");
    if (fd == 0) $fatal(1, "cannot open %s", trace_f);
    while ($fscanf(fd, "%h", v) == 1) toks.push_back(v);
    $fclose(fd);
    if (gold_f != "") begin
      gfd = $fopen(gold_f, "r");
      if (gfd == 0) $fatal(1, "cannot open %s", gold_f);
    end
    $display("[TB] %s: %0d tokens, GAP=%0d%% BP=%0d%%", trace_f, toks.size(), gap_pct, bp_pct);
  end

  // ---------------------------------------------------------------------------
  // Token driver
  // ---------------------------------------------------------------------------
  initial begin
    repeat (3) @(posedge clk);
    @(negedge clk) rst_n = 1'b1;
    foreach (toks[i]) begin
      @(negedge clk);
      while ($urandom_range(99) < gap_pct) begin
        tok_valid = 1'b0;
        @(negedge clk);
      end
      tok_valid = 1'b1;
      tok_id    = toks[i][TOKEN_W-1:0];
      #1;
      while (!tok_ready) begin        // ready seen here == ready at next posedge
        @(negedge clk);
        #1;
      end
      @(posedge clk);                 // handshake happens on this edge
    end
    @(negedge clk) tok_valid = 1'b0;
    driver_done = 1'b1;
  end

  // ---------------------------------------------------------------------------
  // Beat sink + checker
  // ---------------------------------------------------------------------------
  function automatic string beat2str(hac_beat_t b);
    case (b.kind)
      BEAT_CHAR:  return $sformatf("C %02x", b.data);
      BEAT_START: return "S";
      BEAT_END:   return $sformatf("E %0d", b.err);
      default:    return "A";
    endcase
  endfunction

  function automatic string pretty(hac_beat_t b);
    case (b.kind)
      BEAT_CHAR:  return (b.data == 8'h0a) ? "\\n" : $sformatf("%c", b.data);
      BEAT_START: return "<START>";
      BEAT_END:   return $sformatf("<END err=%0d>\n", b.err);
      default:    return "<ABORT>\n";
    endcase
  endfunction

  string  text_seen = "";
  longint t_start = -1;

  initial begin
    string got, exp;
    @(posedge rst_n);
    forever begin
      @(negedge clk);
      beat_ready = ($urandom_range(99) >= bp_pct);
      #1;
      if (beat_valid && beat_ready) begin   // this beat transfers at next posedge
        got = beat2str(beat);
        text_seen = {text_seen, pretty(beat)};
        nbeats++;
        if (beat.kind == BEAT_END || beat.kind == BEAT_ABORT)
          $display("[TB]   call closed (%s): %0d cycles from <tool_call> accept to END/ABORT beat",
                   got, cycle + 1 - t_start);
        if (gfd != 0) begin
          if ($fgets(exp, gfd) == 0) begin
            $error("beat %0d: got '%s' but golden file has no more beats", nbeats, got);
            errors++;
          end else begin
            exp = exp.substr(0, exp.len() - 2);   // strip newline
            if (got != exp) begin
              $error("beat %0d: got '%s' expected '%s'", nbeats, got, exp);
              errors++;
            end
          end
        end
      end
    end
  end

  // latency start marker (the dispatcher will own the real counter)
  always @(posedge clk) if (call_start) t_start <= cycle;

  // ---------------------------------------------------------------------------
  // Assertions on the interface
  // ---------------------------------------------------------------------------
  // once valid, a beat must stay put until it is taken
  hac_beat_t prev_beat;
  logic      prev_stalled = 1'b0;
  always @(posedge clk) begin
    if (rst_n && prev_stalled && !(beat_valid && beat == prev_beat)) begin
      $error("beat changed or dropped while stalled");
      errors++;
    end
    prev_stalled <= beat_valid && !beat_ready;
    prev_beat    <= beat;
  end

  // ---------------------------------------------------------------------------
  // End of test
  // ---------------------------------------------------------------------------
  initial begin
    string extra;
    wait (driver_done);
    repeat (40) @(posedge clk);
    if (beat_valid) begin $error("beats still pending at end of test"); errors++; end
    if (gfd != 0 && $fgets(extra, gfd) != 0) begin
      $error("golden file has beats the DUT never produced (next: %s)", extra);
      errors++;
    end
    $display("[TB] stream seen by parser:\n%s", text_seen);
    $display("[TB] counters: tokens=%0d call_tokens=%0d unknown=%0d aborts=%0d stall_cycles=%0d",
             cnt_tokens, cnt_call_tokens, cnt_unknown, cnt_aborts, cnt_stall);
    if (cnt_tokens != toks.size()) begin
      $error("accepted %0d tokens, trace has %0d", cnt_tokens, toks.size());
      errors++;
    end
    if (errors == 0) $display("[TB] PASS  %s  (%0d beats)", trace_f, nbeats);
    else             $display("[TB] FAIL  %s  (%0d errors)", trace_f, errors);
    $finish;
  end

  initial begin
    #2_000_000;
    $fatal(1, "timeout");
  end

endmodule
