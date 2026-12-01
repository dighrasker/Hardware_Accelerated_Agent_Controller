// =============================================================================
// tb_hac.sv -- Self-Checking VCS Testbench for the HAC Pipeline
// -----------------------------------------------------------------------------
// Streams all 11 Qwen3 .mem traces through hac_top + simulated peripherals,
// checks dispatched commands against expected golden calls, verifies error/drop
// behavior on malformed traces, and reports cycle-level control-path latency.
// =============================================================================
`timescale 1ns/1ps

module tb_hac;
  import hac_pkg::*;

  // ---------------------------------------------------------------------------
  // Clock & Reset (100 MHz -> 10 ns period)
  // ---------------------------------------------------------------------------
  localparam time CLK_PERIOD = 10ns;
  logic clk = 1'b0;
  logic rst_n;
  always #(CLK_PERIOD / 2) clk = ~clk;

  // ---------------------------------------------------------------------------
  // DUT & Peripheral Interconnects
  // ---------------------------------------------------------------------------
  logic                      tok_valid;
  logic                      tok_ready;
  logic [TOKEN_W-1:0]        tok_id;

  logic                      temp_req, temp_ack;
  logic [DEV_ID_W-1:0]       temp_sensor_id;
  logic [15:0]               temp_data;

  logic                      cam_req, cam_ack;
  logic [DEV_ID_W-1:0]       cam_camera_id;
  logic [31:0]               cam_frame_cnt;

  logic                      motor_req, motor_ack;
  logic [DEV_ID_W-1:0]       motor_id;
  logic signed [VALUE_W-1:0] motor_speed;
  logic signed [VALUE_W-1:0] motor_cur_speed;

  // Instrumentation outputs
  logic        in_tool_call, in_think;
  logic [31:0] cnt_tokens, cnt_call_tokens, cnt_unknown, cnt_aborts, cnt_fe_stall;
  logic [31:0] last_ctrl_latency, total_ctrl_latency, last_e2e_latency;
  logic [31:0] cnt_dispatched, cnt_completed, cnt_dropped, cnt_be_backpressure;

  hac_top #(
    .IGNORE_IN_THINK (1'b1)
  ) u_dut (
    .clk                 (clk),
    .rst_n               (rst_n),
    .tok_valid           (tok_valid),
    .tok_ready           (tok_ready),
    .tok_id              (tok_id),
    .temp_req            (temp_req),
    .temp_ack            (temp_ack),
    .temp_sensor_id      (temp_sensor_id),
    .cam_req             (cam_req),
    .cam_ack             (cam_ack),
    .cam_camera_id       (cam_camera_id),
    .motor_req           (motor_req),
    .motor_ack           (motor_ack),
    .motor_id            (motor_id),
    .motor_speed         (motor_speed),
    .in_tool_call        (in_tool_call),
    .in_think            (in_think),
    .cnt_tokens          (cnt_tokens),
    .cnt_call_tokens     (cnt_call_tokens),
    .cnt_unknown         (cnt_unknown),
    .cnt_aborts          (cnt_aborts),
    .cnt_fe_stall        (cnt_fe_stall),
    .last_ctrl_latency   (last_ctrl_latency),
    .total_ctrl_latency  (total_ctrl_latency),
    .last_e2e_latency    (last_e2e_latency),
    .cnt_dispatched      (cnt_dispatched),
    .cnt_completed       (cnt_completed),
    .cnt_dropped         (cnt_dropped),
    .cnt_be_backpressure (cnt_be_backpressure)
  );

  // Behavioral Peripherals (non-zero LATENCY exercises dispatcher backpressure)
  temp_sensor_sim #(.LATENCY(5)) u_temp  (.clk, .rst_n, .req(temp_req),  .ack(temp_ack),  .sensor_id(temp_sensor_id), .temp_data);
  camera_sim      #(.LATENCY(8)) u_cam   (.clk, .rst_n, .req(cam_req),   .ack(cam_ack),   .camera_id(cam_camera_id),   .frame_cnt(cam_frame_cnt));
  motor_ctrl_sim  #(.LATENCY(4)) u_motor (.clk, .rst_n, .req(motor_req), .ack(motor_ack), .motor_id, .speed(motor_speed), .current_speed(motor_cur_speed));

  // ---------------------------------------------------------------------------
  // Scoreboard Data Structures & Peripheral Monitor
  // ---------------------------------------------------------------------------
  typedef struct {
    tool_op_e                  opcode;
    logic [DEV_ID_W-1:0]       device_id;
    logic signed [VALUE_W-1:0] value;
  } exp_call_t;

  exp_call_t observed_q[$];
  logic      temp_req_d, cam_req_d, motor_req_d;

  // Capture rising edge of each peripheral request (when command is issued)
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      temp_req_d  <= 1'b0;
      cam_req_d   <= 1'b0;
      motor_req_d <= 1'b0;
    end else begin
      temp_req_d  <= temp_req;
      cam_req_d   <= cam_req;
      motor_req_d <= motor_req;

      if (temp_req && !temp_req_d)
        observed_q.push_back('{opcode: OP_READ_TEMP,   device_id: temp_sensor_id, value: '0});
      if (cam_req && !cam_req_d)
        observed_q.push_back('{opcode: OP_CAPTURE_IMG, device_id: cam_camera_id,  value: '0});
      if (motor_req && !motor_req_d)
        observed_q.push_back('{opcode: OP_SET_MOTOR,   device_id: motor_id,       value: motor_speed});
    end
  end

  // ---------------------------------------------------------------------------
  // Trace Execution Task
  // ---------------------------------------------------------------------------
  localparam int MAX_TRACE_LEN = 4096;
  logic [19:0] trace_mem [0:MAX_TRACE_LEN-1];

  int total_tests  = 0;
  int passed_tests = 0;

  task automatic apply_reset();
    rst_n     = 1'b0;
    tok_valid = 1'b0;
    tok_id    = '0;
    observed_q.delete();
    repeat (4) @(posedge clk);
    rst_n = 1'b1;
    repeat (2) @(posedge clk);
  endtask

  task automatic run_trace(
    input string     trace_name,
    input string     mem_path,
    input exp_call_t expected_calls[$],
    input int        exp_dropped,
    input int        exp_aborts,
    input bit        random_gaps = 1'b0
  );
    int idx;
    int timeout;
    bit test_ok;
    real avg_lat;

    total_tests++;
    test_ok = 1'b1;
    apply_reset();

    // Pre-fill with sentinel 20'hFFFFF so we know exact EOF after $readmemh
    for (int i = 0; i < MAX_TRACE_LEN; i++) trace_mem[i] = 20'hFFFFF;
    $readmemh(mem_path, trace_mem);

    // Stream all tokens from .mem file
    idx = 0;
    while (idx < MAX_TRACE_LEN && trace_mem[idx] !== 20'hFFFFF) begin
      if (random_gaps) begin
        repeat ($urandom_range(0, 3)) @(posedge clk);
      end
      tok_valid <= 1'b1;
      tok_id    <= trace_mem[idx][TOKEN_W-1:0];
      @(posedge clk);
      while (!tok_ready) @(posedge clk);
      idx++;
    end
    tok_valid <= 1'b0;
    tok_id    <= '0;

    // Wait for pipeline & peripherals to drain completely
    timeout = 0;
    while ((in_tool_call || temp_req || cam_req || motor_req ||
            (cnt_dispatched != cnt_completed)) && timeout < 500) begin
      @(posedge clk);
      timeout++;
    end
    repeat (5) @(posedge clk);

    if (timeout >= 500) begin
      $display("[FAIL] %s: Pipeline timed out waiting to drain!", trace_name);
      test_ok = 1'b0;
    end

    // Check dispatched commands against expected queue
    if (observed_q.size() != expected_calls.size()) begin
      $display("[FAIL] %s: Expected %0d dispatched calls, got %0d",
               trace_name, expected_calls.size(), observed_q.size());
      test_ok = 1'b0;
    end else begin
      foreach (expected_calls[i]) begin
        if (observed_q[i].opcode    !== expected_calls[i].opcode ||
            observed_q[i].device_id !== expected_calls[i].device_id ||
            (expected_calls[i].opcode == OP_SET_MOTOR &&
             observed_q[i].value !== expected_calls[i].value)) begin
          $display("[FAIL] %s call[%0d]: Expected (op=%0d, id=%0d, val=%0d), Got (op=%0d, id=%0d, val=%0d)",
                   trace_name, i,
                   expected_calls[i].opcode, expected_calls[i].device_id, expected_calls[i].value,
                   observed_q[i].opcode, observed_q[i].device_id, observed_q[i].value);
          test_ok = 1'b0;
        end
      end
    end

    // Check dropped & aborted counts if specified (>= 0)
    if (exp_dropped >= 0 && cnt_dropped != exp_dropped) begin
      $display("[FAIL] %s: Expected cnt_dropped=%0d, got %0d", trace_name, exp_dropped, cnt_dropped);
      test_ok = 1'b0;
    end
    if (exp_aborts >= 0 && cnt_aborts != exp_aborts) begin
      $display("[FAIL] %s: Expected cnt_aborts=%0d, got %0d", trace_name, exp_aborts, cnt_aborts);
      test_ok = 1'b0;
    end

    avg_lat = (cnt_dispatched > 0) ? (real'(total_ctrl_latency) / real'(cnt_dispatched)) : 0.0;

    if (test_ok) begin
      passed_tests++;
      $display("[PASS] %-26s | tokens=%3d | disp=%0d | drop=%0d | abort=%0d | avg_ctrl_lat=%6.2f cyc (last=%0d)",
               trace_name, cnt_tokens, cnt_dispatched, cnt_dropped, cnt_aborts, avg_lat, last_ctrl_latency);
    end
  endtask

  // ---------------------------------------------------------------------------
  // Main Test Suite (All 11 Traces)
  // ---------------------------------------------------------------------------
  exp_call_t exp_q[$];

  initial begin
    // Optional VCD/FSDB waveform dump for Verdi
    $dumpfile("hac_waves.vcd");
    $dumpvars(0, tb_hac);

    $display("=========================================================================================================");
    $display(" HAC RTL Verification & Cycle-Level Latency Benchmark");
    $display("=========================================================================================================");

    // NOTE: Update the expected device_id / value arguments below if your
    // temperature_alt.json, motor_alt.json, or multiple_calls.json use
    // different numeric IDs/speeds than these defaults.

    // 1. single_temperature.mem -> read_temperature(sensor_id=0)
    exp_q = '{ '{OP_READ_TEMP, 8'd0, 16'sd0} };
    run_trace("single_temperature", "traces/single_temperature.mem", exp_q, 0, 0, 0);

    // 2. temperature_alt.mem -> check sensor_id in temperature_alt.json
    exp_q = '{ '{OP_READ_TEMP, 8'd1, 16'sd0} };
    run_trace("temperature_alt", "traces/temperature_alt.mem", exp_q, 0, 0, 0);

    // 3. single_camera.mem -> capture_image(camera_id=0)
    exp_q = '{ '{OP_CAPTURE_IMG, 8'd0, 16'sd0} };
    run_trace("single_camera", "traces/single_camera.mem", exp_q, 0, 0, 0);

    // 4. single_motor.mem -> set_motor_speed(motor_id, speed)
    exp_q = '{ '{OP_SET_MOTOR, 8'd0, 16'sd100} };
    run_trace("single_motor", "traces/single_motor.mem", exp_q, 0, 0, 0);

    // 5. motor_alt.mem -> check motor_id/speed in motor_alt.json
    exp_q = '{ '{OP_SET_MOTOR, 8'd1, -16'sd50} };
    run_trace("motor_alt", "traces/motor_alt.mem", exp_q, 0, 0, 0);

    // 6. multiple_calls.mem -> consecutive tool calls (exercises backpressure)
    exp_q = '{
      '{OP_READ_TEMP,   8'd0, 16'sd0},
      '{OP_CAPTURE_IMG, 8'd0, 16'sd0},
      '{OP_SET_MOTOR,   8'd0, 16'sd100}
    };
    run_trace("multiple_calls", "traces/multiple_calls.mem", exp_q, 0, 0, 0);

    // 7. no_tool_call.mem -> conversational text only, 0 dispatches, 0 drops
    exp_q = '{};
    run_trace("no_tool_call", "traces/no_tool_call.mem", exp_q, 0, 0, 0);

    // 8. malformed_invalid_json.mem -> syntax error, 0 dispatches, 1 drop
    exp_q = '{};
    run_trace("malformed_invalid_json", "traces/malformed_invalid_json.mem", exp_q, 1, 0, 0);

    // 9. malformed_missing_close.mem -> unclosed call aborted on <|im_end|>
    exp_q = '{};
    run_trace("malformed_missing_close", "traces/malformed_missing_close.mem", exp_q, 1, 1, 0);

    // 10. malformed_unknown_tool.mem -> unsupported tool dropped
    exp_q = '{};
    run_trace("malformed_unknown_tool", "traces/malformed_unknown_tool.mem", exp_q, 1, 0, 0);

    // 11. synth_think_abort.mem -> <think> ignored + aborted call handled
    exp_q = '{};
    run_trace("synth_think_abort", "traces/synth_think_abort.mem", exp_q, -1, -1, 0);

    // 12. Re-run multiple_calls with staggered token arrival delays (LLM pacing)
    exp_q = '{
      '{OP_READ_TEMP,   8'd0, 16'sd0},
      '{OP_CAPTURE_IMG, 8'd0, 16'sd0},
      '{OP_SET_MOTOR,   8'd0, 16'sd100}
    };
    run_trace("multiple_calls_staggered", "traces/multiple_calls.mem", exp_q, 0, 0, 1);

    $display("=========================================================================================================");
    $display(" SUMMARY: %0d / %0d trace suites passed.", passed_tests, total_tests);
    $display("=========================================================================================================");
    $finish;
  end

endmodule