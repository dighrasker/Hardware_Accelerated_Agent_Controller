// =============================================================================
// hac_top.sv -- Top-Level Wrapper for the Hardware-Accelerated Agent Controller
// -----------------------------------------------------------------------------
// Integrates:
//   1. token_detokenizer (Frontend: Qwen3 token IDs -> in-band ASCII beats)
//   2. json_tool_parser  (Backend:  ASCII beat stream -> validated hac_cmd_t)
//   3. cmd_dispatcher    (Backend:  command routing, peripheral req/ack, and
//                                   cycle-level latency instrumentation)
// =============================================================================
module hac_top
  import hac_pkg::*;
#(
  parameter bit IGNORE_IN_THINK = 1'b1
)(
  input  logic                       clk,
  input  logic                       rst_n,

  // ---- upstream: Qwen3 token stream from NPU / trace driver ----
  input  logic                       tok_valid,
  output logic                       tok_ready,
  input  logic [TOKEN_W-1:0]         tok_id,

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

  // ---- frontend status & instrumentation ----
  output logic                       in_tool_call,
  output logic                       in_think,
  output logic [31:0]                cnt_tokens,
  output logic [31:0]                cnt_call_tokens,
  output logic [31:0]                cnt_unknown,
  output logic [31:0]                cnt_aborts,
  output logic [31:0]                cnt_fe_stall,

  // ---- backend dispatch & latency instrumentation ----
  output logic [31:0]                last_ctrl_latency,  // <tool_call> -> periph_req
  output logic [31:0]                total_ctrl_latency, // sum of valid ctrl latencies
  output logic [31:0]                last_dispatch_latency,  // </tool_call> -> periph_req
  output logic [31:0]                total_dispatch_latency, // sum over dispatched calls
  output logic [31:0]                last_e2e_latency,   // <tool_call> -> periph_ack
  output logic [31:0]                total_e2e_latency,  // sum of e2e latencies over completed calls
  output logic [31:0]                cnt_dispatched,     // valid commands issued
  output logic [31:0]                cnt_completed,      // peripheral acks received
  output logic [31:0]                cnt_dropped,        // commands dropped due to err
  output logic [31:0]                cnt_be_backpressure, // cycles cmd_valid && !cmd_ready
  output logic                       ts_overflow,         // timing FIFO overflowed (sticky)

  // ---- timing pulses (exposed for testbench / MMIO) ----
  output logic                       call_start,  // <tool_call> accepted
  output logic                       call_close   // token closing the call accepted
);

  // ---------------------------------------------------------------------------
  // Internal Inter-Stage Wires
  // ---------------------------------------------------------------------------
  // Frontend (token_detokenizer) -> Parser (json_tool_parser)
  logic      beat_valid;
  logic      beat_ready;
  hac_beat_t beat;

  // The token that ends a call: </tool_call>, end-of-sequence, or a new
  // <tool_call> while one is open. One per call, same as call_start.
  assign call_close = tok_valid && tok_ready && in_tool_call &&
                      (tok_id == TOK_TOOL_END  || tok_id == TOK_IM_END ||
                       tok_id == TOK_ENDOFTEXT || tok_id == TOK_TOOL_START);

  // Parser (json_tool_parser) -> Dispatcher (cmd_dispatcher)
  logic      cmd_valid;
  logic      cmd_ready;
  hac_cmd_t  cmd;

  // ---------------------------------------------------------------------------
  // 1. Frontend: Token Detokenizer (instantiates token_rom internally)
  // ---------------------------------------------------------------------------
  token_detokenizer #(
    .IGNORE_IN_THINK (IGNORE_IN_THINK)
  ) u_detokenizer (
    .clk             (clk),
    .rst_n           (rst_n),
    .tok_valid       (tok_valid),
    .tok_ready       (tok_ready),
    .tok_id          (tok_id),
    .beat_valid      (beat_valid),
    .beat_ready      (beat_ready),
    .beat            (beat),
    .call_start      (call_start),
    .in_tool_call    (in_tool_call),
    .in_think        (in_think),
    .cnt_tokens      (cnt_tokens),
    .cnt_call_tokens (cnt_call_tokens),
    .cnt_unknown     (cnt_unknown),
    .cnt_aborts      (cnt_aborts),
    .cnt_stall       (cnt_fe_stall)
  );

  // ---------------------------------------------------------------------------
  // 2. Backend Stage 1: Streaming JSON & Tool-Call Parser
  // ---------------------------------------------------------------------------
  json_tool_parser u_parser (
    .clk        (clk),
    .rst_n      (rst_n),
    .beat_valid (beat_valid),
    .beat_ready (beat_ready),
    .beat       (beat),
    .cmd_valid  (cmd_valid),
    .cmd_ready  (cmd_ready),
    .cmd        (cmd)
  );

  // ---------------------------------------------------------------------------
  // 3. Backend Stage 2: Command Dispatcher & Cycle Latency Counters
  // ---------------------------------------------------------------------------
  cmd_dispatcher u_dispatcher (
    .clk                (clk),
    .rst_n              (rst_n),
    .cmd_valid          (cmd_valid),
    .cmd_ready          (cmd_ready),
    .cmd                (cmd),
    .call_start         (call_start),
    .call_close         (call_close),
    .temp_req           (temp_req),
    .temp_ack           (temp_ack),
    .temp_sensor_id     (temp_sensor_id),
    .cam_req            (cam_req),
    .cam_ack            (cam_ack),
    .cam_camera_id      (cam_camera_id),
    .motor_req          (motor_req),
    .motor_ack          (motor_ack),
    .motor_id           (motor_id),
    .motor_speed        (motor_speed),
    .last_ctrl_latency  (last_ctrl_latency),
    .total_ctrl_latency (total_ctrl_latency),
    .last_dispatch_latency  (last_dispatch_latency),
    .total_dispatch_latency (total_dispatch_latency),
    .last_e2e_latency   (last_e2e_latency),
    .total_e2e_latency  (total_e2e_latency),
    .cnt_dispatched     (cnt_dispatched),
    .cnt_completed      (cnt_completed),
    .cnt_dropped        (cnt_dropped),
    .cnt_backpressure   (cnt_be_backpressure),
    .ts_overflow        (ts_overflow)
  );

endmodule
