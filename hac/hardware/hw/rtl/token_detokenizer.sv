// =============================================================================
// token_detokenizer.sv -- HAC frontend
// -----------------------------------------------------------------------------
// Input : Qwen3 token IDs, one per handshake        (tok_valid / tok_ready)
// Output: a stream of hac_beat_t "beats"            (beat_valid / beat_ready)
//         START, one CHAR per ASCII byte of the JSON, then END or ABORT.
//
// Three jobs:
//   1. Gatekeeper  - tracks whether we're inside <tool_call>...</tool_call>
//                    (and <think>...</think>). Tokens outside a call are
//                    thrown away at 1 token/cycle and never stall.
//   2. ROM lookup  - token_rom turns a token ID into up to 16 ASCII bytes.
//                    A token inside a call that misses the ROM sets a sticky
//                    error bit that rides out on the END beat.
//   3. Serializer  - a small holding buffer that plays those bytes out one
//                    beat per cycle. tok_ready drops while it is busy, so
//                    backpressure from the parser flows back to the source.
//
// Timing: a token accepted on cycle N shows its first beat on cycle N+1, and
// the next token can be accepted on the same cycle the last beat leaves, so
// a k-byte token costs exactly k cycles when the parser never stalls.
// =============================================================================
module token_detokenizer
  import hac_pkg::*;
#(
  // 1: ignore everything (including <tool_call>) between <think> and </think>
  parameter bit IGNORE_IN_THINK = 1'b1
)(
  input  logic                clk,
  input  logic                rst_n,

  // ---- upstream: token IDs from the NPU / testbench ----
  input  logic                tok_valid,
  output logic                tok_ready,
  input  logic [TOKEN_W-1:0]  tok_id,

  // ---- downstream: beats to json_tool_parser ----
  output logic                beat_valid,
  input  logic                beat_ready,
  output hac_beat_t           beat,

  // ---- status / instrumentation ----
  output logic                call_start,       // 1-cycle pulse on the cycle
                                                // <tool_call> is accepted:
                                                // START of the latency timer
  output logic                in_tool_call,
  output logic                in_think,
  output logic [31:0]         cnt_tokens,       // all tokens accepted
  output logic [31:0]         cnt_call_tokens,  // tokens accepted inside calls
  output logic [31:0]         cnt_unknown,      // ROM misses inside calls
  output logic [31:0]         cnt_aborts,       // calls closed by ABORT
  output logic [31:0]         cnt_stall         // cycles tok_valid && !tok_ready
);

  localparam int MAX_BEATS = MAX_TOK_BYTES;          // >= 2 (ABORT + START)
  localparam int CNT_W     = $clog2(MAX_BEATS + 1);

  // ---------------------------------------------------------------------------
  // 1. Classify the incoming token (pure comparators, no state)
  // ---------------------------------------------------------------------------
  logic is_start, is_end, is_eos, is_think_s, is_think_e;
  assign is_start   = (tok_id == TOK_TOOL_START);
  assign is_end     = (tok_id == TOK_TOOL_END);
  assign is_eos     = (tok_id == TOK_IM_END) || (tok_id == TOK_ENDOFTEXT);
  assign is_think_s = (tok_id == TOK_THINK_START);
  assign is_think_e = (tok_id == TOK_THINK_END);

  // ---------------------------------------------------------------------------
  // 2. ROM lookup (combinational)
  // ---------------------------------------------------------------------------
  logic                       rom_hit;
  logic [TOK_LEN_W-1:0]       rom_len;
  logic [MAX_TOK_BYTES*8-1:0] rom_bytes;

  token_rom u_rom (
    .token_id (tok_id),
    .hit      (rom_hit),
    .len      (rom_len),
    .bytes    (rom_bytes)
  );

  // ---------------------------------------------------------------------------
  // 3. Decide what this token WOULD do if accepted
  // ---------------------------------------------------------------------------
  // blind: inside <think> we ignore everything. in_think can only become 1
  // while NOT in a call, so blind implies !in_tool_call.
  logic blind;
  assign blind = IGNORE_IN_THINK && in_think;

  logic                          load;        // token produces >= 1 beat
  logic [CNT_W-1:0]              load_cnt;    // how many beats
  hac_beat_t [MAX_BEATS-1:0]     load_beats;  // the beats themselves
  logic                          unknown;     // ROM miss inside a call
  logic                          gives_abort; // for the abort counter
  logic                          call_err;    // sticky: saw unknown token

  always_comb begin
    load        = 1'b0;
    load_cnt    = '0;
    load_beats  = '0;
    unknown     = 1'b0;
    gives_abort = 1'b0;

    if (blind) begin
      // swallow (state updates happen in the sequential block)
    end else if (is_start) begin
      load = 1'b1;
      if (in_tool_call) begin
        // new <tool_call> before the old one closed: kill the old one first
        load_beats[0] = '{kind: BEAT_ABORT, data: 8'h00, err: 1'b0};
        load_beats[1] = '{kind: BEAT_START, data: 8'h00, err: 1'b0};
        load_cnt      = CNT_W'(2);
        gives_abort   = 1'b1;
      end else begin
        load_beats[0] = '{kind: BEAT_START, data: 8'h00, err: 1'b0};
        load_cnt      = CNT_W'(1);
      end
    end else if (in_tool_call) begin
      if (is_end) begin
        load          = 1'b1;
        load_beats[0] = '{kind: BEAT_END, data: 8'h00, err: call_err};
        load_cnt      = CNT_W'(1);
      end else if (is_eos) begin
        load          = 1'b1;
        load_beats[0] = '{kind: BEAT_ABORT, data: 8'h00, err: 1'b0};
        load_cnt      = CNT_W'(1);
        gives_abort   = 1'b1;
      end else if (rom_hit) begin
        load     = (rom_len != '0);
        load_cnt = CNT_W'(rom_len);
        for (int i = 0; i < MAX_BEATS; i++)
          load_beats[i] = '{kind: BEAT_CHAR, data: rom_bytes[8*i +: 8], err: 1'b0};
      end else begin
        unknown = 1'b1;
      end
    end
    // else: outside any call -> nothing to emit
  end

  // ---------------------------------------------------------------------------
  // 4. Holding buffer / serializer
  // ---------------------------------------------------------------------------
  hac_beat_t [MAX_BEATS-1:0] hb;       // beats waiting to go out
  logic [CNT_W-1:0]          hb_cnt;   // how many are valid (0 = empty)
  logic [CNT_W-1:0]          hb_pos;   // which one is on the output now

  logic beat_fire, hb_last, hb_free, tok_fire;
  assign beat_valid = (hb_cnt != '0);
  assign beat       = hb[hb_pos];
  assign beat_fire  = beat_valid && beat_ready;
  assign hb_last    = (hb_pos == hb_cnt - CNT_W'(1));
  // buffer is free now, or will be free after this cycle's final beat leaves
  assign hb_free    = (hb_cnt == '0) || (beat_fire && hb_last);

  // Tokens that emit nothing (prose, <think> content, ROM misses) never wait.
  // NOTE: tok_ready depends combinationally on tok_id and beat_ready. That is
  // legal for a valid/ready receiver (ready may depend on valid/data), but
  // the source must not make tok_valid depend on tok_ready.
  assign tok_ready  = hb_free || !load;
  assign tok_fire   = tok_valid && tok_ready;

  assign call_start = tok_fire && is_start && !blind;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      hb              <= '0;
      hb_cnt          <= '0;
      hb_pos          <= '0;
      in_tool_call    <= 1'b0;
      in_think        <= 1'b0;
      call_err        <= 1'b0;
      cnt_tokens      <= '0;
      cnt_call_tokens <= '0;
      cnt_unknown     <= '0;
      cnt_aborts      <= '0;
      cnt_stall       <= '0;
    end else begin
      // ---- drain one beat ----
      if (beat_fire) begin
        if (hb_last) begin
          hb_cnt <= '0;
          hb_pos <= '0;
        end else begin
          hb_pos <= hb_pos + CNT_W'(1);
        end
      end

      // ---- accept one token (a load overrides the drain above) ----
      if (tok_fire) begin
        if (load) begin
          hb     <= load_beats;
          hb_cnt <= load_cnt;
          hb_pos <= '0;
        end

        // gatekeeper state
        if (!blind && is_start) begin
          in_tool_call <= 1'b1;
          call_err     <= 1'b0;
        end else if (in_tool_call && (is_end || is_eos)) begin
          in_tool_call <= 1'b0;
          call_err     <= 1'b0;
        end else if (in_tool_call && unknown) begin
          call_err     <= 1'b1;
        end

        // think tracking (only outside calls)
        if (!in_tool_call) begin
          if (!blind && is_think_s)      in_think <= 1'b1;
          else if (is_think_e || is_eos) in_think <= 1'b0;
        end

        // counters
        cnt_tokens <= cnt_tokens + 32'd1;
        if (in_tool_call || (!blind && is_start)) cnt_call_tokens <= cnt_call_tokens + 32'd1;
        if (unknown)     cnt_unknown <= cnt_unknown + 32'd1;
        if (gives_abort) cnt_aborts  <= cnt_aborts  + 32'd1;
      end

      if (tok_valid && !tok_ready) cnt_stall <= cnt_stall + 32'd1;
    end
  end

endmodule
