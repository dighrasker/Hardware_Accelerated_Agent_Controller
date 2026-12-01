// =============================================================================
// json_tool_parser.sv -- HAC Streaming JSON & Tool-Call Parser
// -----------------------------------------------------------------------------
// Consumes the in-band beat stream from token_detokenizer and emits a single
// validated (or error-flagged) hac_cmd_t packet per tool call.
//
// Grammar supported (Qwen3 Hermes tool-call format):
//   { "name": "<tool>", "arguments": { "<arg1>": <int>, ... } }
// =============================================================================
module json_tool_parser
  import hac_pkg::*;
(
  input  logic       clk,
  input  logic       rst_n,

  // ---- upstream: beat stream from token_detokenizer ----
  input  logic       beat_valid,
  output logic       beat_ready,
  input  hac_beat_t  beat,

  // ---- downstream: parsed command to cmd_dispatcher ----
  output logic       cmd_valid,
  input  logic       cmd_ready,
  output hac_cmd_t   cmd
);

  // ---------------------------------------------------------------------------
  // FSM States & Field Tracking
  // ---------------------------------------------------------------------------
  typedef enum logic [4:0] {
    S_IDLE,           // Waiting for BEAT_START
    S_TOP_LBRACE,     // Expecting outer '{'
    S_TOP_KEY_START,  // Expecting '"' for top-level key (or '}' if empty)
    S_TOP_KEY,        // Reading top-level key ("name" or "arguments")
    S_TOP_COLON,      // Expecting ':' after top-level key
    S_NAME_VAL_START, // Expecting '"' for tool name string
    S_NAME_VAL,       // Reading tool name string
    S_ARG_LBRACE,     // Expecting '{' for "arguments" object
    S_ARG_KEY_START,  // Expecting '"' for argument key, or '}' if empty args
    S_ARG_KEY,        // Reading argument key ("sensor_id", "speed", etc.)
    S_ARG_COLON,      // Expecting ':' after argument key
    S_ARG_VAL_START,  // Expecting '-' or '0'..'9' for integer argument
    S_ARG_VAL,        // Accumulating digits until ',' or '}'
    S_ARG_NEXT,       // After argument value: expecting ',' or '}'
    S_TOP_NEXT,       // After top-level value: expecting ',' or '}'
    S_WAIT_END,       // Outer '}' seen; ignoring trailing whitespace until BEAT_END
    S_ERR_DRAIN,      // Syntax/range error seen; ignore BEAT_CHAR until BEAT_END/ABORT
    S_EMIT            // Holding cmd_valid until cmd_ready handshake completes
  } state_e;

  typedef enum logic [2:0] {
    FLD_NONE,
    FLD_NAME,
    FLD_ARGUMENTS,
    FLD_SENSOR_ID,
    FLD_CAMERA_ID,
    FLD_MOTOR_ID,
    FLD_SPEED
  } field_e;

  state_e state;
  field_e cur_field;

  // String matching shift register (16 bytes = 128 bits)
  logic [KW_W-1:0] sr;
  logic [4:0]      str_len; // Saturates at 17 (>16 means guaranteed mismatch)

  // Integer accumulator (32-bit unsigned magnitude + sign bit)
  logic [31:0]     num_acc;
  logic            num_neg;
  logic            num_has_digit;

  // Command fields being assembled
  tool_op_e                    opcode_r;
  logic [DEV_ID_W-1:0]         dev_id_r;
  logic signed [VALUE_W-1:0]   val_r;
  hac_err_e                    err_r;

  // Argument presence tracking
  logic seen_name;
  logic seen_sensor;
  logic seen_camera;
  logic seen_motor;
  logic seen_speed;

  // ---------------------------------------------------------------------------
  // Handshake & Outputs
  // ---------------------------------------------------------------------------
  // Ready to accept beats whenever we aren't stalled holding a finished command
  assign beat_ready = (state != S_EMIT);
  assign cmd_valid  = (state == S_EMIT);

  assign cmd = '{
    opcode    : opcode_r,
    device_id : dev_id_r,
    value     : val_r,
    err       : err_r
  };

  wire beat_fire = beat_valid && beat_ready;
  wire [7:0] ch  = beat.data;

  // ---------------------------------------------------------------------------
  // Combinational Helpers for Keyword / Tool / Range Evaluation
  // ---------------------------------------------------------------------------
  function automatic field_e decode_top_key(input logic [KW_W-1:0] s, input logic [4:0] len);
    if (len <= 5'd16) begin
      if (s == KW_NAME)      return FLD_NAME;
      if (s == KW_ARGUMENTS) return FLD_ARGUMENTS;
    end
    return FLD_NONE;
  endfunction

  function automatic field_e decode_arg_key(input logic [KW_W-1:0] s, input logic [4:0] len);
    if (len <= 5'd16) begin
      if (s == KW_SENSOR_ID) return FLD_SENSOR_ID;
      if (s == KW_CAMERA_ID) return FLD_CAMERA_ID;
      if (s == KW_MOTOR_ID)  return FLD_MOTOR_ID;
      if (s == KW_SPEED)     return FLD_SPEED;
    end
    return FLD_NONE;
  endfunction

  function automatic tool_op_e decode_tool_name(input logic [KW_W-1:0] s, input logic [4:0] len);
    if (len <= 5'd16) begin
      if (s == KW_READ_TEMPERATURE) return OP_READ_TEMP;
      if (s == KW_CAPTURE_IMAGE)    return OP_CAPTURE_IMG;
      if (s == KW_SET_MOTOR_SPEED)  return OP_SET_MOTOR;
    end
    return OP_NONE;
  endfunction

  // Final validation at BEAT_END
  function automatic hac_err_e validate_packet(
    input logic     fe_err,
    input state_e   st,
    input hac_err_e cur_err,
    input tool_op_e op,
    input logic     s_name,
    input logic     s_sensor,
    input logic     s_camera,
    input logic     s_motor,
    input logic     s_speed
  );
    if (fe_err)               return ERR_UNKNOWN_TOKEN;
    if (cur_err != ERR_NONE)  return cur_err;
    if (st != S_WAIT_END)     return ERR_BAD_JSON; // Unclosed braces or truncated JSON
    if (!s_name)              return ERR_BAD_JSON;
    if (op == OP_NONE)        return ERR_UNKNOWN_TOOL;

    unique case (op)
      // each tool must get EXACTLY its own arguments: missing -> MISSING_ARG,
      // another tool's argument (e.g. read_temperature + speed) -> BAD_JSON
      OP_READ_TEMP   : return !s_sensor ? ERR_MISSING_ARG :
                              (s_camera || s_motor || s_speed)  ? ERR_BAD_JSON : ERR_NONE;
      OP_CAPTURE_IMG : return !s_camera ? ERR_MISSING_ARG :
                              (s_sensor || s_motor || s_speed)  ? ERR_BAD_JSON : ERR_NONE;
      OP_SET_MOTOR   : return !(s_motor && s_speed) ? ERR_MISSING_ARG :
                              (s_sensor || s_camera)            ? ERR_BAD_JSON : ERR_NONE;
      default        : return ERR_UNKNOWN_TOOL;
    endcase
  endfunction

  // ---------------------------------------------------------------------------
  // Sequential FSM & Datapath
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state         <= S_IDLE;
      cur_field     <= FLD_NONE;
      sr            <= '0;
      str_len       <= '0;
      num_acc       <= '0;
      num_neg       <= 1'b0;
      num_has_digit <= 1'b0;
      opcode_r      <= OP_NONE;
      dev_id_r      <= '0;
      val_r         <= '0;
      err_r         <= ERR_NONE;
      seen_name     <= 1'b0;
      seen_sensor   <= 1'b0;
      seen_camera   <= 1'b0;
      seen_motor    <= 1'b0;
      seen_speed    <= 1'b0;
    end else begin
      // Clear output hold once dispatcher accepts command
      if (state == S_EMIT && cmd_ready) begin
        state <= S_IDLE;
      end

      if (beat_fire) begin
        // ---------------------------------------------------------------------
        // In-band Control Beats (START / END / ABORT) override character states
        // ---------------------------------------------------------------------
        unique case (beat.kind)
          BEAT_START: begin
            state         <= S_TOP_LBRACE;
            cur_field     <= FLD_NONE;
            sr            <= '0;
            str_len       <= '0;
            num_acc       <= '0;
            num_neg       <= 1'b0;
            num_has_digit <= 1'b0;
            opcode_r      <= OP_NONE;
            dev_id_r      <= '0;
            val_r         <= '0;
            err_r         <= ERR_NONE;
            seen_name     <= 1'b0;
            seen_sensor   <= 1'b0;
            seen_camera   <= 1'b0;
            seen_motor    <= 1'b0;
            seen_speed    <= 1'b0;
          end

          BEAT_ABORT: begin
            opcode_r <= OP_NONE;
            dev_id_r <= '0;
            val_r    <= '0;
            err_r    <= ERR_ABORTED;
            state    <= S_EMIT;
          end

          BEAT_END: begin
            err_r <= validate_packet(
              beat.err, state, err_r, opcode_r,
              seen_name, seen_sensor, seen_camera, seen_motor, seen_speed
            );
            state <= S_EMIT;
          end

          // -------------------------------------------------------------------
          // Character Stream Processing (BEAT_CHAR)
          // -------------------------------------------------------------------
          BEAT_CHAR: begin
            unique case (state)
              S_IDLE, S_ERR_DRAIN: begin
                // Ignore stray characters outside a call or after an error
              end

              S_TOP_LBRACE: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_LBRACE) begin
                  state <= S_TOP_KEY_START;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_TOP_KEY_START: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_QUOTE) begin
                  sr      <= '0;
                  str_len <= '0;
                  state   <= S_TOP_KEY;
                end else if (ch == CH_RBRACE) begin
                  state <= S_WAIT_END;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_TOP_KEY: begin
                if (ch == CH_QUOTE) begin
                  cur_field <= decode_top_key(sr, str_len);
                  if (decode_top_key(sr, str_len) == FLD_NONE) begin
                    err_r <= ERR_BAD_JSON;
                    state <= S_ERR_DRAIN;
                  end else begin
                    state <= S_TOP_COLON;
                  end
                end else begin
                  sr      <= {sr[KW_W-9:0], ch};
                  str_len <= (str_len < 5'd17) ? (str_len + 5'd1) : str_len;
                end
              end

              S_TOP_COLON: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_COLON) begin
                  state <= (cur_field == FLD_NAME) ? S_NAME_VAL_START : S_ARG_LBRACE;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_NAME_VAL_START: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_QUOTE) begin
                  sr      <= '0;
                  str_len <= '0;
                  state   <= S_NAME_VAL;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_NAME_VAL: begin
                if (ch == CH_QUOTE) begin
                  seen_name <= 1'b1;
                  opcode_r  <= decode_tool_name(sr, str_len);
                  if (decode_tool_name(sr, str_len) == OP_NONE) begin
                    err_r <= ERR_UNKNOWN_TOOL;
                    state <= S_ERR_DRAIN;
                  end else begin
                    state <= S_TOP_NEXT;
                  end
                end else begin
                  sr      <= {sr[KW_W-9:0], ch};
                  str_len <= (str_len < 5'd17) ? (str_len + 5'd1) : str_len;
                end
              end

              S_ARG_LBRACE: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_LBRACE) begin
                  state <= S_ARG_KEY_START;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_ARG_KEY_START: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_QUOTE) begin
                  sr      <= '0;
                  str_len <= '0;
                  state   <= S_ARG_KEY;
                end else if (ch == CH_RBRACE) begin
                  state <= S_TOP_NEXT; // Empty arguments object: {}
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_ARG_KEY: begin
                if (ch == CH_QUOTE) begin
                  cur_field <= decode_arg_key(sr, str_len);
                  if (decode_arg_key(sr, str_len) == FLD_NONE) begin
                    err_r <= ERR_BAD_JSON;
                    state <= S_ERR_DRAIN;
                  end else begin
                    state <= S_ARG_COLON;
                  end
                end else begin
                  sr      <= {sr[KW_W-9:0], ch};
                  str_len <= (str_len < 5'd17) ? (str_len + 5'd1) : str_len;
                end
              end

              S_ARG_COLON: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_COLON) begin
                  num_acc       <= '0;
                  num_neg       <= 1'b0;
                  num_has_digit <= 1'b0;
                  state         <= S_ARG_VAL_START;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_ARG_VAL_START: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_MINUS) begin
                  num_neg <= 1'b1;
                  state   <= S_ARG_VAL;
                end else if (is_digit(ch)) begin
                  num_acc       <= 32'(ch - CH_0);
                  num_has_digit <= 1'b1;
                  state         <= S_ARG_VAL;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_ARG_VAL: begin
                if (is_digit(ch)) begin
                  // Saturate accumulator at 32'h7FFF_FFFF to detect large overflows cleanly
                  if (num_acc > 32'd214748364)
                    num_acc <= 32'h7FFF_FFFF;
                  else
                    num_acc <= (num_acc << 3) + (num_acc << 1) + 32'(ch - CH_0);
                  num_has_digit <= 1'b1;
                end else if (is_ws(ch) || ch == CH_COMMA || ch == CH_RBRACE) begin
                  if (!num_has_digit) begin
                    // Standalone '-' with no digits
                    err_r <= ERR_BAD_JSON;
                    state <= S_ERR_DRAIN;
                  end else if (cur_field == FLD_SPEED) begin
                    // Signed 16-bit range check: [-32768, 32767]
                    if ((!num_neg && num_acc > 32'd32767) || (num_neg && num_acc > 32'd32768)) begin
                      err_r <= ERR_RANGE;
                      state <= S_ERR_DRAIN;
                    end else begin
                      val_r      <= num_neg ? -VALUE_W'(num_acc[15:0]) : VALUE_W'(num_acc[15:0]);
                      seen_speed <= 1'b1;
                      state      <= (ch == CH_COMMA) ? S_ARG_KEY_START :
                                    (ch == CH_RBRACE) ? S_TOP_NEXT : S_ARG_NEXT;
                    end
                  end else begin
                    // Unsigned 8-bit device_id check: [0, 255]
                    if (num_neg || num_acc > 32'd255) begin
                      err_r <= ERR_RANGE;
                      state <= S_ERR_DRAIN;
                    end else begin
                      dev_id_r <= DEV_ID_W'(num_acc[7:0]);
                      if (cur_field == FLD_SENSOR_ID) seen_sensor <= 1'b1;
                      if (cur_field == FLD_CAMERA_ID) seen_camera <= 1'b1;
                      if (cur_field == FLD_MOTOR_ID)  seen_motor  <= 1'b1;
                      state <= (ch == CH_COMMA) ? S_ARG_KEY_START :
                               (ch == CH_RBRACE) ? S_TOP_NEXT : S_ARG_NEXT;
                    end
                  end
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_ARG_NEXT: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_COMMA) begin
                  state <= S_ARG_KEY_START;
                end else if (ch == CH_RBRACE) begin
                  state <= S_TOP_NEXT;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_TOP_NEXT: begin
                if (is_ws(ch)) begin
                  // stay
                end else if (ch == CH_COMMA) begin
                  state <= S_TOP_KEY_START;
                end else if (ch == CH_RBRACE) begin
                  state <= S_WAIT_END;
                end else begin
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              S_WAIT_END: begin
                if (!is_ws(ch)) begin
                  // Extra non-whitespace garbage after closing '}'
                  err_r <= ERR_BAD_JSON;
                  state <= S_ERR_DRAIN;
                end
              end

              default: state <= S_IDLE;
            endcase
          end
        endcase
      end
    end
  end

endmodule
