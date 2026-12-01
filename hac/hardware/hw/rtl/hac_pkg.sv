// =============================================================================
// hac_pkg.sv -- Shared definitions for the Hardware Agent Controller (HAC)
// -----------------------------------------------------------------------------
// EVERY HAC module imports this package. If you change something here, tell
// your partner: it is the contract between the frontend (token_detokenizer)
// and the backend (json_tool_parser / cmd_dispatcher), and it mirrors the
// constants in sw/hac_token_rom.h that the gem5 software team uses.
//
// Sections
//   1. Token stream parameters + Qwen3 special-token IDs
//   2. Frontend -> parser "beat" stream (the internal interface)
//   3. Parser -> dispatcher command packet
//   4. ASCII + keyword constants (for the JSON parser)
// =============================================================================
package hac_pkg;

  // ---------------------------------------------------------------------------
  // 1. Token stream
  // ---------------------------------------------------------------------------
  // Qwen3 vocab size is 151,936 -> needs ceil(log2(151936)) = 18 bits.
  // The .mem traces store each ID as 5 hex digits (20 bits); the TB truncates.
  localparam int TOKEN_W = 18;

  // Longest ASCII string any ROM token can expand to. The longest token seen in
  // the traces is "_temperature" (12 bytes), so 8 would NOT be enough.
  localparam int MAX_TOK_BYTES = 16;
  localparam int TOK_LEN_W     = $clog2(MAX_TOK_BYTES + 1);   // 0..16 -> 5 bits

  // Qwen3 special tokens (single IDs, never split by BPE).
  localparam logic [TOKEN_W-1:0] TOK_ENDOFTEXT   = 18'd151643; // <|endoftext|>
  localparam logic [TOKEN_W-1:0] TOK_IM_START    = 18'd151644; // <|im_start|>
  localparam logic [TOKEN_W-1:0] TOK_IM_END      = 18'd151645; // <|im_end|>
  localparam logic [TOKEN_W-1:0] TOK_TOOL_START  = 18'd151657; // <tool_call>
  localparam logic [TOKEN_W-1:0] TOK_TOOL_END    = 18'd151658; // </tool_call>
  localparam logic [TOKEN_W-1:0] TOK_THINK_START = 18'd151667; // <think>
  localparam logic [TOKEN_W-1:0] TOK_THINK_END   = 18'd151668; // </think>

  // ---------------------------------------------------------------------------
  // 2. Frontend -> parser interface: a stream of "beats" (valid/ready)
  // ---------------------------------------------------------------------------
  // Start/end of a call travel IN-BAND on the same stream as the characters,
  // so ordering is guaranteed: the parser can never see END before the last
  // character of the JSON. (Separate start/end pulse wires next to a byte
  // stream would race with bytes still sitting in the serializer.)
  //
  // Per tool call the parser sees exactly one of:
  //     START  CHAR* END(err)     -- normal close with </tool_call>
  //     START  CHAR* ABORT        -- call cut off (<|im_end|>, EOS, or a new
  //                                  <tool_call> before the old one closed)
  typedef enum logic [1:0] {
    BEAT_CHAR  = 2'd0,  // data = one ASCII byte of the JSON payload
    BEAT_START = 2'd1,  // <tool_call> accepted: reset parser state
    BEAT_END   = 2'd2,  // </tool_call> accepted: validate + emit command
    BEAT_ABORT = 2'd3   // call ended without </tool_call>: drop it
  } beat_kind_e;

  typedef struct packed {
    beat_kind_e  kind;  // [10:9]
    logic [7:0]  data;  // [8:1]  valid only when kind == BEAT_CHAR
    logic        err;   // [0]    valid only on BEAT_END: 1 = frontend saw a
                        //        token inside the call that is not in the ROM
  } hac_beat_t;         // 11 bits total

  // ---------------------------------------------------------------------------
  // 3. Parser -> dispatcher command packet
  // ---------------------------------------------------------------------------
  // The handshake (valid/ready) is a separate wire, not a struct field.
  typedef enum logic [1:0] {
    OP_NONE        = 2'd0,
    OP_READ_TEMP   = 2'd1,  // read_temperature(sensor_id)
    OP_CAPTURE_IMG = 2'd2,  // capture_image(camera_id)
    OP_SET_MOTOR   = 2'd3   // set_motor_speed(motor_id, speed)
  } tool_op_e;

  typedef enum logic [2:0] {
    ERR_NONE          = 3'd0,
    ERR_UNKNOWN_TOKEN = 3'd1,  // frontend: token inside call not in ROM
    ERR_ABORTED       = 3'd2,  // frontend: call never closed
    ERR_BAD_JSON      = 3'd3,  // parser: syntax error (e.g. "sensor_id":})
    ERR_UNKNOWN_TOOL  = 3'd4,  // parser: name isn't one of the 3 tools
    ERR_MISSING_ARG   = 3'd5,  // parser: required argument absent
    ERR_RANGE         = 3'd6   // parser: number doesn't fit its field
  } hac_err_e;

  localparam int DEV_ID_W = 8;    // sensor_id / camera_id / motor_id: 0..255
  localparam int VALUE_W  = 16;   // speed: signed 16-bit

  typedef struct packed {
    tool_op_e                    opcode;
    logic [DEV_ID_W-1:0]         device_id;
    logic signed [VALUE_W-1:0]   value;     // only OP_SET_MOTOR uses this
    hac_err_e                    err;       // != ERR_NONE -> dispatcher drops
  } hac_cmd_t;

  // ---------------------------------------------------------------------------
  // 4. ASCII + keyword constants
  // ---------------------------------------------------------------------------
  localparam logic [7:0] CH_LBRACE = 8'h7B;  // {
  localparam logic [7:0] CH_RBRACE = 8'h7D;  // }
  localparam logic [7:0] CH_QUOTE  = 8'h22;  // "
  localparam logic [7:0] CH_COLON  = 8'h3A;  // :
  localparam logic [7:0] CH_COMMA  = 8'h2C;  // ,
  localparam logic [7:0] CH_MINUS  = 8'h2D;  // -
  localparam logic [7:0] CH_SPACE  = 8'h20;
  localparam logic [7:0] CH_TAB    = 8'h09;
  localparam logic [7:0] CH_LF     = 8'h0A;
  localparam logic [7:0] CH_CR     = 8'h0D;
  localparam logic [7:0] CH_0      = 8'h30;
  localparam logic [7:0] CH_9      = 8'h39;

  function automatic logic is_ws(input logic [7:0] c);
    return (c == CH_SPACE) || (c == CH_TAB) || (c == CH_LF) || (c == CH_CR);
  endfunction

  function automatic logic is_digit(input logic [7:0] c);
    return (c >= CH_0) && (c <= CH_9);
  endfunction

  // Keyword strings for the parser's shift-register match.
  // A SystemVerilog string literal assigned to a packed vector is
  // right-justified with the FIRST character in the MOST significant byte.
  // That matches a shift register filled as  sr <= {sr[N-9:0], ch};
  // so after shifting in "name", sr[31:0] == KW_NAME.
  localparam int KW_W = 8 * 16;   // longest keyword is 16 chars
  localparam logic [KW_W-1:0] KW_READ_TEMPERATURE = "read_temperature"; // 16
  localparam logic [KW_W-1:0] KW_CAPTURE_IMAGE    = "capture_image";    // 13
  localparam logic [KW_W-1:0] KW_SET_MOTOR_SPEED  = "set_motor_speed";  // 15
  localparam logic [KW_W-1:0] KW_NAME             = "name";
  localparam logic [KW_W-1:0] KW_ARGUMENTS        = "arguments";
  localparam logic [KW_W-1:0] KW_SENSOR_ID        = "sensor_id";
  localparam logic [KW_W-1:0] KW_CAMERA_ID        = "camera_id";
  localparam logic [KW_W-1:0] KW_MOTOR_ID         = "motor_id";
  localparam logic [KW_W-1:0] KW_SPEED            = "speed";
  // Tip for the parser: clear sr on every opening quote and compare all KW_W
  // bits, so "xname" != "name". Also count characters: a string longer than
  // 16 chars shifts its first chars out the top and could alias a keyword
  // (e.g. "zzzread_temperature"), so treat len > 16 as "no match".

endpackage
