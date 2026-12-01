// =============================================================================
// cmd_dispatcher.sv -- HAC Command Dispatcher & Latency Instrumentation
// -----------------------------------------------------------------------------
// Consumes validated hac_cmd_t packets from json_tool_parser, drops error
// packets, routes valid commands to the target peripheral via req/ack
// handshakes, propagates backpressure upstream, and measures cycle-accurate
// control-path latency from token_detokenizer.call_start to peripheral req.
// =============================================================================
module cmd_dispatcher
  import hac_pkg::*;
(
  input  logic                       clk,
  input  logic                       rst_n,

  // ---- upstream: parsed command from json_tool_parser ----
  input  logic                       cmd_valid,
  output logic                       cmd_ready,
  input  hac_cmd_t                   cmd,

  // ---- sideband timing trigger from token_detokenizer ----
  input  logic                       call_start, // 1-cycle pulse on <tool_call>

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
  output logic [31:0]                last_ctrl_latency,  // <tool_call> -> periph_req
  output logic [31:0]                total_ctrl_latency, // sum of valid ctrl latencies
  output logic [31:0]                last_e2e_latency,   // <tool_call> -> periph_ack
  output logic [31:0]                cnt_dispatched,     // valid commands issued
  output logic [31:0]                cnt_completed,      // peripheral acks received
  output logic [31:0]                cnt_dropped,        // commands dropped due to err
  output logic [31:0]                cnt_backpressure    // cycles cmd_valid && !cmd_ready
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

  // Latency measurement state
  logic        timer_active;
  logic [31:0] timer_cnt;
  logic        ctrl_lat_captured;

  // ---------------------------------------------------------------------------
  // Handshake & Peripheral Output Muxing
  // ---------------------------------------------------------------------------
  assign cmd_ready = (state == S_IDLE);

  wire cmd_fire = cmd_valid && cmd_ready;

  // Drive peripheral requests combinationally from active_cmd while in S_DISPATCH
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
        default        : ; // No request driven
      endcase
    end
  end

  // Select acknowledgment from the currently active peripheral
  logic active_ack;
  always_comb begin
    unique case (active_cmd.opcode)
      OP_READ_TEMP   : active_ack = temp_ack;
      OP_CAPTURE_IMG : active_ack = cam_ack;
      OP_SET_MOTOR   : active_ack = motor_ack;
      default        : active_ack = 1'b1; // Safety fallback so FSM never wedges
    endcase
  end

  wire any_periph_req = temp_req || cam_req || motor_req;

  // ---------------------------------------------------------------------------
  // Sequential Dispatch Control & Cycle Counters
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state              <= S_IDLE;
      active_cmd         <= '0;
      timer_active       <= 1'b0;
      timer_cnt          <= '0;
      ctrl_lat_captured  <= 1'b0;
      last_ctrl_latency  <= '0;
      total_ctrl_latency <= '0;
      last_e2e_latency   <= '0;
      cnt_dispatched     <= '0;
      cnt_completed      <= '0;
      cnt_dropped        <= '0;
      cnt_backpressure   <= '0;
    end else begin
      // -----------------------------------------------------------------------
      // 1. Latency Timer Control
      // -----------------------------------------------------------------------
      // Start timer on the cycle <tool_call> is accepted by token_detokenizer.
      // Note: if call_start fires while S_DISPATCH is still finishing a prior
      // call, timer restarts for the new call as soon as it enters the pipeline.
      if (call_start) begin
        timer_active      <= 1'b1;
        timer_cnt         <= 32'd1; // Count the acceptance cycle itself
        ctrl_lat_captured <= 1'b0;
      end else if (timer_active) begin
        timer_cnt <= timer_cnt + 32'd1;
      end

      // Capture control-path latency on the FIRST cycle periph_req goes high
      if (any_periph_req && timer_active && !ctrl_lat_captured) begin
        last_ctrl_latency  <= timer_cnt;
        total_ctrl_latency <= total_ctrl_latency + timer_cnt;
        ctrl_lat_captured  <= 1'b1;
      end

      // -----------------------------------------------------------------------
      // 2. Dispatch State Machine
      // -----------------------------------------------------------------------
      unique case (state)
        S_IDLE: begin
          if (cmd_fire) begin
            if (cmd.err != ERR_NONE || cmd.opcode == OP_NONE) begin
              // Invalid / aborted / malformed tool call: drop silently
              cnt_dropped  <= cnt_dropped + 32'd1;
              timer_active <= 1'b0;
            end else begin
              // Valid command: latch and begin peripheral handshake next cycle
              active_cmd     <= cmd;
              state          <= S_DISPATCH;
              cnt_dispatched <= cnt_dispatched + 32'd1;
            end
          end
        end

        S_DISPATCH: begin
          if (active_ack) begin
            state         <= S_IDLE;
            cnt_completed <= cnt_completed + 32'd1;
            if (timer_active) begin
              last_e2e_latency <= timer_cnt;
              timer_active     <= 1'b0;
            end
          end
        end

        default: state <= S_IDLE;
      endcase

      // -----------------------------------------------------------------------
      // 3. Backpressure Counter
      // -----------------------------------------------------------------------
      if (cmd_valid && !cmd_ready) begin
        cnt_backpressure <= cnt_backpressure + 32'd1;
      end
    end
  end

endmodule