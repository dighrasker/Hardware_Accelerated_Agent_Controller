// =============================================================================
// tb_hac.sv -- full-pipeline testbench + metrics collection for hac_top
// -----------------------------------------------------------------------------
// One trace per run (scripts/run_metrics.py runs them all):
//   +TRACE=<file.mem>     token IDs, one hex per line                (required)
//   +EXPECT=<file.expect> spec outcome per call (expected_calls.py)  (optional)
//   +CSV=<file.csv>       append one row per call                    (optional)
//   +GAP=<0..99>          % chance of an idle cycle before each token
//   +PACE=<n>             fixed idle cycles between tokens (LLM pacing)
//   +SEED=<n>             random seed
//   +VCD                  dump hac_waves.vcd
//
// What it measures, per tool call (all in clock cycles; "t_x" = cycle of x):
//   t_start  <tool_call> accepted               (hac_top.call_start)
//   t_close  token that closed the call accepted (hac_top.call_close)
//   t_cmd    parser -> dispatcher handshake
//   t_req    first cycle the peripheral request is high
//   t_ack    peripheral ack
//   toolcall_lat = t_req - t_start      (metric 1)
//   dispatch_lat = t_req - t_close      (metric 2)
//   e2e_lat      = t_ack - t_start
// Per trace: tokens / cycles while streaming        (metric 3)
// Per call:  RTL outcome vs. the spec outcome         (metric 4)
// It also checks the RTL's own latency counters agree with these monitors.
//
// Inputs are driven on the falling edge, so there are no TB/DUT races.
// =============================================================================
`timescale 1ns/1ps

module tb_hac;
  import hac_pkg::*;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;                       // 100 MHz in sim (cycles are what count)

  // ---------------------------------------------------------------------------
  // DUT + peripherals
  // ---------------------------------------------------------------------------
  logic                      tok_valid = 1'b0;
  logic                      tok_ready;
  logic [TOKEN_W-1:0]        tok_id = '0;
  logic                      temp_req, temp_ack, cam_req, cam_ack, motor_req, motor_ack;
  logic [DEV_ID_W-1:0]       temp_sensor_id, cam_camera_id, motor_id;
  logic signed [VALUE_W-1:0] motor_speed, motor_cur_speed;
  logic [15:0]               temp_data;
  logic [31:0]               cam_frame_cnt;
  logic                      in_tool_call, in_think, ts_overflow, call_start, call_close;
  logic [31:0] cnt_tokens, cnt_call_tokens, cnt_unknown, cnt_aborts, cnt_fe_stall;
  logic [31:0] last_ctrl_latency, total_ctrl_latency, last_dispatch_latency, total_dispatch_latency;
  logic [31:0] last_e2e_latency, total_e2e_latency, cnt_dispatched, cnt_completed, cnt_dropped, cnt_be_backpressure;

  hac_top #(.IGNORE_IN_THINK(1'b1)) u_dut (.*);

  temp_sensor_sim #(.LATENCY(5)) u_temp  (.clk, .rst_n, .req(temp_req),  .ack(temp_ack),
                                          .sensor_id(temp_sensor_id), .temp_data);
  camera_sim      #(.LATENCY(8)) u_cam   (.clk, .rst_n, .req(cam_req),   .ack(cam_ack),
                                          .camera_id(cam_camera_id), .frame_cnt(cam_frame_cnt));
  motor_ctrl_sim  #(.LATENCY(4)) u_motor (.clk, .rst_n, .req(motor_req), .ack(motor_ack),
                                          .motor_id, .speed(motor_speed),
                                          .current_speed(motor_cur_speed));

  // ---------------------------------------------------------------------------
  // Config
  // ---------------------------------------------------------------------------
  string       trace_f, exp_f = "", csv_f = "";
  int          gap_pct = 0, pace = 0, seed = 1;
  logic [31:0] toks[$];
  string       exp_q[$];
  int          errors = 0;
  longint      cycle = 0;
  longint      t_first_offer = -1, t_last_accept = -1;
  longint      t_last_ctrl = -1, t_last_e2e = -1;
  bit          driver_done = 1'b0;

  always @(posedge clk) cycle <= cycle + 1;

  initial begin
    int fd;
    logic [31:0] v;
    string line;
    if (!$value$plusargs("TRACE=%s", trace_f)) $fatal(1, "need +TRACE=<file.mem>");
    void'($value$plusargs("EXPECT=%s", exp_f));
    void'($value$plusargs("CSV=%s", csv_f));
    void'($value$plusargs("GAP=%d", gap_pct));
    void'($value$plusargs("PACE=%d", pace));
    void'($value$plusargs("SEED=%d", seed));
    void'($urandom(seed));
    if ($test$plusargs("VCD")) begin
      $dumpfile("hac_waves.vcd");
      $dumpvars(0, tb_hac);
    end
    fd = $fopen(trace_f, "r");
    if (fd == 0) $fatal(1, "cannot open %s", trace_f);
    while ($fscanf(fd, "%h", v) == 1) toks.push_back(v);
    $fclose(fd);
    if (exp_f != "") begin
      fd = $fopen(exp_f, "r");
      if (fd == 0) $fatal(1, "cannot open %s", exp_f);
      while ($fgets(line, fd) != 0) begin
        if (line.len() > 0 && line[line.len()-1] == "\n") line = line.substr(0, line.len()-2);
        if (line.len() > 0) exp_q.push_back(line);
      end
      $fclose(fd);
    end
  end

  // ---------------------------------------------------------------------------
  // Token driver (drive on negedge, decide handshake just before posedge)
  // ---------------------------------------------------------------------------
  initial begin
    repeat (3) @(posedge clk);
    @(negedge clk) rst_n = 1'b1;
    foreach (toks[i]) begin
      @(negedge clk);
      if (i > 0) repeat (pace) begin tok_valid = 1'b0; @(negedge clk); end
      while ($urandom_range(99) < gap_pct) begin tok_valid = 1'b0; @(negedge clk); end
      tok_valid = 1'b1;
      tok_id    = toks[i][TOKEN_W-1:0];
      if (t_first_offer < 0) t_first_offer = cycle + 1;   // next posedge
      #1;
      while (!tok_ready) begin @(negedge clk); #1; end
      @(posedge clk);
      t_last_accept = cycle;
    end
    @(negedge clk) tok_valid = 1'b0;
    driver_done = 1'b1;
  end

  // ---------------------------------------------------------------------------
  // Per-call monitors
  // ---------------------------------------------------------------------------
  typedef struct {
    longint   t_start, t_close, t_cmd, t_req, t_ack;
    bit       has_cmd;
    hac_cmd_t cmd;
    bit       req_ok;      // peripheral saw the same args the parser produced
  } call_t;

  call_t calls[$];
  int    n_closed = 0, n_cmd = 0;
  int    disp_idx[$];      // indices of dispatched calls, in dispatch order
  int    n_req = 0, n_ack = 0;
  logic  any_req_d = 1'b0;
  wire   any_req = temp_req || cam_req || motor_req;
  wire   any_ack = (temp_req && temp_ack) || (cam_req && cam_ack) || (motor_req && motor_ack);

  always @(posedge clk) if (rst_n) begin
    call_t c;
    // these sample pre-edge values: the event happens on this edge
    if (call_close && n_closed < calls.size()) begin
      calls[n_closed].t_close = cycle;
      n_closed++;
    end
    if (call_start) begin
      c = '{t_start: cycle, t_close: -1, t_cmd: -1, t_req: -1, t_ack: -1,
            has_cmd: 0, cmd: '0, req_ok: 0};
      calls.push_back(c);
    end
    if (u_dut.cmd_valid && u_dut.cmd_ready) begin
      if (n_cmd >= calls.size()) begin
        $error("command with no matching <tool_call>");
        errors++;
      end else begin
        calls[n_cmd].t_cmd   = cycle;
        calls[n_cmd].has_cmd = 1;
        calls[n_cmd].cmd     = u_dut.cmd;
        if (u_dut.cmd.err == ERR_NONE && u_dut.cmd.opcode != OP_NONE) disp_idx.push_back(n_cmd);
        n_cmd++;
      end
    end
    if (any_req && !any_req_d) begin                       // first cycle of a request
      if (n_req >= disp_idx.size()) begin
        $error("peripheral request with no dispatched command");
        errors++;
      end else begin
        int k;
        hac_cmd_t m;
        k = disp_idx[n_req];
        m = calls[k].cmd;
        calls[k].t_req  = cycle;
        calls[k].req_ok =
          (m.opcode == OP_READ_TEMP   && temp_req  && temp_sensor_id == m.device_id) ||
          (m.opcode == OP_CAPTURE_IMG && cam_req   && cam_camera_id  == m.device_id) ||
          (m.opcode == OP_SET_MOTOR   && motor_req && motor_id == m.device_id &&
                                         motor_speed == m.value);
        n_req++;
      end
    end
    if (any_ack && n_ack < disp_idx.size()) begin
      calls[disp_idx[n_ack]].t_ack = cycle;
      n_ack++;
    end
    // Track full trace completion cycles (controller drained & peripheral drained)
    if ((tok_valid && tok_ready) || u_dut.beat_valid || (u_dut.cmd_valid && u_dut.cmd_ready) ||
        (any_req && !any_req_d)) begin
      t_last_ctrl = cycle;
    end
    if ((tok_valid && tok_ready) || u_dut.beat_valid || u_dut.cmd_valid || any_req || any_ack) begin
      t_last_e2e = cycle;
    end
    any_req_d <= any_req && !any_ack;   // a new req can only start after ack
  end

  // ---------------------------------------------------------------------------
  // End of test: grade, write CSV, print summary
  // ---------------------------------------------------------------------------
  function automatic string outcome_str(call_t c);
    if (!c.has_cmd) return "none";
    if (c.cmd.err != ERR_NONE || c.cmd.opcode == OP_NONE)
      return $sformatf("X err%0d", c.cmd.err);
    return $sformatf("D %0d %0d %0d", c.cmd.opcode, c.cmd.device_id,
                     (c.cmd.opcode == OP_SET_MOTOR) ? int'(c.cmd.value) : 0);
  endfunction

  initial begin
    int idle, fd, n_correct, n_graded, n_disp;
    longint stream_cycles, trace_ctrl_cycles, trace_e2e_cycles, sum_tc, sum_dl, sum_e2e;
    string got, exp, ename;
    bit ok;
    wait (driver_done);
    idle = 0;
    while (idle < 40) begin
      @(posedge clk);
      if (any_req || u_dut.beat_valid || u_dut.cmd_valid) idle = 0; else idle++;
    end

    if (csv_f != "") fd = $fopen(csv_f, "a");
    n_correct = 0; n_graded = 0; n_disp = 0; sum_tc = 0; sum_dl = 0; sum_e2e = 0;
    ename = trace_f;
    foreach (calls[i]) begin
      got = outcome_str(calls[i]);
      exp = (i < exp_q.size()) ? exp_q[i] : "?";
      ok  = 1'b1;
      if (exp_f != "") begin
        n_graded++;
        if (exp.substr(0, 0) == "D") ok = (got == exp) && calls[i].req_ok && calls[i].t_ack >= 0;
        else                         ok = (got.substr(0, 0) == "X") || (got == "none");
        if (ok) n_correct++;
        else $display("[TB] MISMATCH %s call %0d: spec='%s' rtl='%s'", trace_f, i, exp, got);
      end
      if (got.substr(0, 0) == "D" && calls[i].t_req >= 0) begin
        n_disp++;
        sum_tc += calls[i].t_req - calls[i].t_start;
        sum_dl += calls[i].t_req - calls[i].t_close;
        if (calls[i].t_ack >= 0) sum_e2e += calls[i].t_ack - calls[i].t_start;
      end
      if (csv_f != "")
        $fdisplay(fd, "%s,%0d,%s,%s,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
          trace_f, i, exp, got, ok, gap_pct, pace,
          calls[i].t_start, calls[i].t_close, calls[i].t_cmd, calls[i].t_req, calls[i].t_ack,
          (calls[i].t_req >= 0) ? calls[i].t_req - calls[i].t_start : -1,
          (calls[i].t_req >= 0) ? calls[i].t_req - calls[i].t_close : -1,
          (calls[i].t_ack >= 0) ? calls[i].t_ack - calls[i].t_start : -1,
          (calls[i].t_cmd >= 0) ? calls[i].t_cmd - calls[i].t_close : -1);
    end
    if (csv_f != "") $fclose(fd);

    // grading: spec lines with no call at all
    if (exp_f != "" && exp_q.size() > calls.size()) begin
      $display("[TB] MISMATCH %s: spec has %0d calls, RTL saw %0d", trace_f, exp_q.size(), calls.size());
      n_graded += exp_q.size() - calls.size();
    end

    // RTL counters must agree with the monitors
    if (cnt_dispatched != n_disp) begin
      $error("cnt_dispatched=%0d but monitors saw %0d", cnt_dispatched, n_disp); errors++;
    end
    if (total_ctrl_latency != sum_tc || total_dispatch_latency != sum_dl || total_e2e_latency != sum_e2e) begin
      $error("RTL latency counters (ctrl %0d, dispatch %0d, e2e %0d) != monitors (%0d, %0d, %0d)",
             total_ctrl_latency, total_dispatch_latency, total_e2e_latency, sum_tc, sum_dl, sum_e2e);
      errors++;
    end
    if (ts_overflow) begin $error("timing FIFO overflow"); errors++; end
    if (cnt_tokens != toks.size()) begin
      $error("accepted %0d of %0d tokens", cnt_tokens, toks.size()); errors++;
    end

    stream_cycles     = t_last_accept - t_first_offer + 1;
    trace_ctrl_cycles = ((t_last_ctrl > t_last_accept) ? t_last_ctrl : t_last_accept) - t_first_offer + 1;
    trace_e2e_cycles  = ((t_last_e2e  > t_last_ctrl)   ? t_last_e2e  : t_last_ctrl)   - t_first_offer + 1;
    $display("[TB] RESULT trace=%s tokens=%0d stream_cycles=%0d trace_ctrl_cycles=%0d trace_e2e_cycles=%0d calls=%0d dispatched=%0d dropped=%0d graded=%0d correct=%0d tb_errors=%0d fe_stall=%0d be_backpressure=%0d",
             trace_f, toks.size(), stream_cycles, trace_ctrl_cycles, trace_e2e_cycles, calls.size(), n_disp, cnt_dropped,
             n_graded, n_correct, errors, cnt_fe_stall, cnt_be_backpressure);
    $finish;
  end

  initial begin
    #50_000_000;
    $fatal(1, "timeout");
  end

endmodule
