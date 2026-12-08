// Synthesis-only wrapper: exposes just the functional ports (tokens in,
// peripheral commands out) so the instrumentation counters, which nothing
// reads, are optimized away. Area of this = cost of the HAC itself.
module hac_core_wrap (
  input  logic clk, rst_n,
  input  logic tok_valid, output logic tok_ready, input logic [17:0] tok_id,
  output logic temp_req, input logic temp_ack, output logic [7:0] temp_sensor_id,
  output logic cam_req,  input logic cam_ack,  output logic [7:0] cam_camera_id,
  output logic motor_req, input logic motor_ack, output logic [7:0] motor_id,
  output logic [15:0] motor_speed
);
  hac_top u (.clk, .rst_n, .tok_valid, .tok_ready, .tok_id,
             .temp_req, .temp_ack, .temp_sensor_id, .cam_req, .cam_ack, .cam_camera_id,
             .motor_req, .motor_ack, .motor_id, .motor_speed,
             .in_tool_call(), .in_think(), .cnt_tokens(), .cnt_call_tokens(), .cnt_unknown(),
             .cnt_aborts(), .cnt_fe_stall(), .last_ctrl_latency(), .total_ctrl_latency(),
             .last_dispatch_latency(), .total_dispatch_latency(), .last_e2e_latency(), .total_e2e_latency(),
             .cnt_dispatched(), .cnt_completed(), .cnt_dropped(), .cnt_be_backpressure(),
             .ts_overflow(), .call_start(), .call_close());
endmodule
