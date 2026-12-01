// =============================================================================
// sim_peripherals.sv -- Behavioral Peripheral Models for HAC Verification
// -----------------------------------------------------------------------------
// Implements simple req/ack handshakes with configurable execution latency.
// When *_req asserts, the peripheral latches its arguments, waits LATENCY
// cycles, and pulses *_ack for 1 cycle.
// =============================================================================

// -----------------------------------------------------------------------------
// 1. Simulated Temperature Sensor: read_temperature(sensor_id)
// -----------------------------------------------------------------------------
module temp_sensor_sim
  import hac_pkg::*;
#(
  parameter int LATENCY = 5
)(
  input  logic                clk,
  input  logic                rst_n,
  input  logic                req,
  output logic                ack,
  input  logic [DEV_ID_W-1:0] sensor_id,
  output logic [15:0]         temp_data
);

  logic [$clog2(LATENCY+2)-1:0] cnt;
  logic                         busy;
  logic [DEV_ID_W-1:0]          latched_id;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      busy       <= 1'b0;
      cnt        <= '0;
      ack        <= 1'b0;
      latched_id <= '0;
      temp_data  <= 16'd0;
    end else begin
      ack <= 1'b0; // 1-cycle pulse

      if (!busy) begin
        // !ack: the dispatcher still holds req for one cycle after our ack
        // pulse; without this check that leftover req starts a 2nd operation
        if (req && !ack) begin
          latched_id <= sensor_id;
          if (LATENCY <= 1) begin
            ack       <= 1'b1;
            temp_data <= 16'd220 + 16'(sensor_id);
            $display("[%0t] TEMP_SENSOR_SIM: read_temperature(sensor_id=%0d)", $time, sensor_id);
          end else begin
            busy <= 1'b1;
            cnt  <= 1;
          end
        end
      end else begin
        if (cnt == LATENCY - 1) begin
          busy      <= 1'b0;
          cnt       <= '0;
          ack       <= 1'b1;
          temp_data <= 16'd220 + 16'(latched_id);
          $display("[%0t] TEMP_SENSOR_SIM: read_temperature(sensor_id=%0d)", $time, latched_id);
        end else begin
          cnt <= cnt + 1;
        end
      end
    end
  end

endmodule

// -----------------------------------------------------------------------------
// 2. Simulated Camera Controller: capture_image(camera_id)
// -----------------------------------------------------------------------------
module camera_sim
  import hac_pkg::*;
#(
  parameter int LATENCY = 8
)(
  input  logic                clk,
  input  logic                rst_n,
  input  logic                req,
  output logic                ack,
  input  logic [DEV_ID_W-1:0] camera_id,
  output logic [31:0]         frame_cnt
);

  logic [$clog2(LATENCY+2)-1:0] cnt;
  logic                         busy;
  logic [DEV_ID_W-1:0]          latched_id;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      busy       <= 1'b0;
      cnt        <= '0;
      ack        <= 1'b0;
      latched_id <= '0;
      frame_cnt  <= 32'd0;
    end else begin
      ack <= 1'b0;

      if (!busy) begin
        // !ack: the dispatcher still holds req for one cycle after our ack
        // pulse; without this check that leftover req starts a 2nd operation
        if (req && !ack) begin
          latched_id <= camera_id;
          if (LATENCY <= 1) begin
            ack       <= 1'b1;
            frame_cnt <= frame_cnt + 32'd1;
            $display("[%0t] CAMERA_SIM: capture_image(camera_id=%0d)", $time, camera_id);
          end else begin
            busy <= 1'b1;
            cnt  <= 1;
          end
        end
      end else begin
        if (cnt == LATENCY - 1) begin
          busy      <= 1'b0;
          cnt       <= '0;
          ack       <= 1'b1;
          frame_cnt <= frame_cnt + 32'd1;
          $display("[%0t] CAMERA_SIM: capture_image(camera_id=%0d)", $time, latched_id);
        end else begin
          cnt <= cnt + 1;
        end
      end
    end
  end

endmodule

// -----------------------------------------------------------------------------
// 3. Simulated Motor Controller: set_motor_speed(motor_id, speed)
// -----------------------------------------------------------------------------
module motor_ctrl_sim
  import hac_pkg::*;
#(
  parameter int LATENCY = 4
)(
  input  logic                       clk,
  input  logic                       rst_n,
  input  logic                       req,
  output logic                       ack,
  input  logic [DEV_ID_W-1:0]        motor_id,
  input  logic signed [VALUE_W-1:0]  speed,
  output logic signed [VALUE_W-1:0]  current_speed
);

  logic [$clog2(LATENCY+2)-1:0] cnt;
  logic                         busy;
  logic [DEV_ID_W-1:0]          latched_id;
  logic signed [VALUE_W-1:0]    latched_speed;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      busy          <= 1'b0;
      cnt           <= '0;
      ack           <= 1'b0;
      latched_id    <= '0;
      latched_speed <= '0;
      current_speed <= '0;
    end else begin
      ack <= 1'b0;

      if (!busy) begin
        // !ack: the dispatcher still holds req for one cycle after our ack
        // pulse; without this check that leftover req starts a 2nd operation
        if (req && !ack) begin
          latched_id    <= motor_id;
          latched_speed <= speed;
          if (LATENCY <= 1) begin
            ack           <= 1'b1;
            current_speed <= speed;
            $display("[%0t] MOTOR_CTRL_SIM: set_motor_speed(motor_id=%0d, speed=%0d)",
                     $time, motor_id, speed);
          end else begin
            busy <= 1'b1;
            cnt  <= 1;
          end
        end
      end else begin
        if (cnt == LATENCY - 1) begin
          busy          <= 1'b0;
          cnt           <= '0;
          ack           <= 1'b1;
          current_speed <= latched_speed;
          $display("[%0t] MOTOR_CTRL_SIM: set_motor_speed(motor_id=%0d, speed=%0d)",
                   $time, latched_id, latched_speed);
        end else begin
          cnt <= cnt + 1;
        end
      end
    end
  end

endmodule
