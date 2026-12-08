// =============================================================================
// cmd_dispatcher.sv -- HAC Command Dispatcher & Latency Instrumentation
// -----------------------------------------------------------------------------
// Consumes validated hac_cmd_t packets from json_tool_parser, drops error
// packets, routes valid commands to the target peripheral via req/ack
// handshakes, propagates backpressure upstream, and measures cycle-accurate
// latency for EVERY call (calls can overlap in the pipeline).
//
// Latency instrumentation (all in clock cycles):
//   ctrl     = <tool_call> accepted   -> first cycle periph req is high
//   dispatch = </tool_call> accepted  -> first cycle periph req is high
//   e2e      = <tool_call> accepted   -> peripheral ack
//
// How per-call timing works: a free-running cycle counter is sampled into two
// small FIFOs -- one entry per call on call_start, one on call_close (the
// token that closes the call: </tool_call>, EOS, or a new <tool_call>).
// Every call produces exactly one command packet (valid or error), so both
// FIFOs are popped on every cmd handshake and stay aligned with the commands.
// (The original single timer was overwritten when the next <tool_call>
// arrived before the previous command reached its peripheral.)
// =============================================================================
module cmd_dispatcher
  import hac_pkg::*;
#(
  parameter int TS_DEPTH = 8   // max calls in flight between <tool_call> and cmd
)(
  input  logic                       clk,
  input  logic                       rst_n,

  // ---- upstream: parsed command from json_tool_parser ----
  input  logic                       cmd_valid,
  output logic                       cmd_ready,
  input  hac_cmd_t                   cmd,

  // ---- sideband timing triggers (1-cycle pulses, from hac_top) ----
  input  logic                       call_start, // <tool_call> accepted
  input  logic                       call_close, // token that closed the call accepted

  // ---- peripheral 0: temperature sensor (read_temperature) ----
  output logic                       temp_req,
  input  logic                       temp_ack,
  output logic [DEV_ID_W-1:0]        temp_sensor_id,

  // ---- peripheral 1: camera controller (capture_image) ----
  output logic                       cam_req,
  input  logic                       cam_ack,
  output logic [DEV_ID_W-1:0]        cam_camera_id,

  // ---- peripheral 2: motor controller (set_motor_speed) ----
  output logic                       motor_req,
  input  logic                       motor_ack,
  output logic [DEV_ID_W-1:0]        motor_id,
  output logic signed [VALUE_W-1:0]  motor_speed,

  // ---- performance & instrumentation counters ----
  output logic [31:0]                last_ctrl_latency,      // <tool_call>  -> periph req
  output logic [31:0]                total_ctrl_latency,     // sum over dispatched calls
  output logic [31:0]                last_dispatch_latency,  // </tool_call> -> periph req
  output logic [31:0]                total_dispatch_latency, // sum over dispatched calls
  output logic [31:0]                last_e2e_latency,       // <tool_call>  -> periph ack
  output logic [31:0]                total_e2e_latency,      // sum of e2e latencies over completed calls
  output logic [31:0]                cnt_dispatched,         // valid commands issued
  output logic [31:0]                cnt_completed,          // peripheral acks received
  output logic [31:0]                cnt_dropped,            // commands dropped due to err
  output logic [31:0]                cnt_backpressure,       // cycles cmd_valid && !cmd_ready
  output logic                       ts_overflow             // sticky: timing FIFO overflowed
);

  // ---------------------------------------------------------------------------
  // State & Holding Registers
  // ---------------------------------------------------------------------------
  typedef enum logic [1:0] {
    S_IDLE     = 2'd0, // Ready to accept next command
    S_DISPATCH = 2'd1  // Holding req high until target peripheral asserts ack
  } state_e;

  state_e   state;
  hac_cmd_t active_cmd;
  logic     first_req_cycle;   // 1 on the first cycle req is high for active_cmd

  // ---------------------------------------------------------------------------
  // Handshake & Peripheral Output Muxing
  // ---------------------------------------------------------------------------
  assign cmd_ready = (state == S_IDLE);

  wire cmd_fire = cmd_valid && cmd_ready;

  always_comb begin
    temp_req       = 1'b0;
    temp_sensor_id = active_cmd.device_id;

    cam_req        = 1'b0;
    cam_camera_id  = active_cmd.device_id;

    motor_req      = 1'b0;
    motor_id       = active_cmd.device_id;
    motor_speed    = active_cmd.value;

    if (state == S_DISPATCH) begin
      unique case (active_cmd.opcode)
        OP_READ_TEMP   : temp_req  = 1'b1;
        OP_CAPTURE_IMG : cam_req   = 1'b1;
        OP_SET_MOTOR   : motor_req = 1'b1;
        default        : ;
      endcase
    end
  end

  logic active_ack;
  always_comb begin
    unique case (active_cmd.opcode)
      OP_READ_TEMP   : active_ack = temp_ack;
      OP_CAPTURE_IMG : active_ack = cam_ack;
      OP_SET_MOTOR   : active_ack = motor_ack;
      default        : active_ack = 1'b1; // Safety fallback so FSM never wedges
    endcase
  end

  // ---------------------------------------------------------------------------
  // Per-call timestamp FIFOs
  // ---------------------------------------------------------------------------
  localparam int PTR_W = $clog2(TS_DEPTH);

  logic [31:0]      cycle;                       // free-running cycle counter
  logic [31:0]      start_ts [TS_DEPTH];
  logic [31:0]      close_ts [TS_DEPTH];
  logic [PTR_W-1:0] s_wr, s_rd, c_wr, c_rd;
  logic [PTR_W:0]   s_cnt, c_cnt;

  // timestamps of the command currently being dispatched
  logic [31:0]      act_start, act_close;

  wire s_pop = cmd_fire && (s_cnt != '0);
  wire c_pop = cmd_fire && (c_cnt != '0);

  // ---------------------------------------------------------------------------
  // Sequential Dispatch Control & Counters
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state                  <= S_IDLE;
      active_cmd             <= '0;
      first_req_cycle        <= 1'b0;
      cycle                  <= '0;
      s_wr <= '0; s_rd <= '0; s_cnt <= '0;
      c_wr <= '0; c_rd <= '0; c_cnt <= '0;
      act_start              <= '0;
      act_close              <= '0;
      last_ctrl_latency      <= '0;
      total_ctrl_latency     <= '0;
      last_dispatch_latency  <= '0;
      total_dispatch_latency <= '0;
      last_e2e_latency       <= '0;
      total_e2e_latency      <= '0;
      cnt_dispatched         <= '0;
      cnt_completed          <= '0;
      cnt_dropped            <= '0;
      cnt_backpressure       <= '0;
      ts_overflow            <= 1'b0;
    end else begin
      cycle <= cycle + 32'd1;

      // ---- timestamp FIFOs: push on call boundaries, pop per command ----
      if (call_start) begin
        start_ts[s_wr] <= cycle;
        s_wr <= s_wr + PTR_W'(1);
      end
      if (call_close) begin
        close_ts[c_wr] <= cycle;
        c_wr <= c_wr + PTR_W'(1);
      end
      if (s_pop) s_rd <= s_rd + PTR_W'(1);
      if (c_pop) c_rd <= c_rd + PTR_W'(1);
      s_cnt <= s_cnt + (PTR_W+1)'(call_start) - (PTR_W+1)'(s_pop);
      c_cnt <= c_cnt + (PTR_W+1)'(call_close) - (PTR_W+1)'(c_pop);
      if ((call_start && s_cnt == (PTR_W+1)'(TS_DEPTH) && !s_pop) ||
          (call_close && c_cnt == (PTR_W+1)'(TS_DEPTH) && !c_pop))
        ts_overflow <= 1'b1;

      // ---- latency capture on the first cycle req is high ----
      if (first_req_cycle) begin
        last_ctrl_latency      <= cycle - act_start;
        total_ctrl_latency     <= total_ctrl_latency + (cycle - act_start);
        last_dispatch_latency  <= cycle - act_close;
        total_dispatch_latency <= total_dispatch_latency + (cycle - act_close);
      end
      first_req_cycle <= 1'b0;

      // ---- dispatch state machine ----
      unique case (state)
        S_IDLE: begin
          if (cmd_fire) begin
            if (cmd.err != ERR_NONE || cmd.opcode == OP_NONE) begin
              cnt_dropped <= cnt_dropped + 32'd1;   // invalid / aborted: drop
            end else begin
              active_cmd      <= cmd;
              act_start       <= start_ts[s_rd];
              act_close       <= close_ts[c_rd];
              state           <= S_DISPATCH;
              first_req_cycle <= 1'b1;
              cnt_dispatched  <= cnt_dispatched + 32'd1;
            end
          end
        end

        S_DISPATCH: begin
          if (active_ack) begin
            state            <= S_IDLE;
            cnt_completed    <= cnt_completed + 32'd1;
            last_e2e_latency  <= cycle - act_start;
            total_e2e_latency <= total_e2e_latency + (cycle - act_start);
          end
        end

        default: state <= S_IDLE;
      endcase

      if (cmd_valid && !cmd_ready) cnt_backpressure <= cnt_backpressure + 32'd1;
    end
  end

endmodule
