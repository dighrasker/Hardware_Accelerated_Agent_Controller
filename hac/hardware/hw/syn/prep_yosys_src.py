#!/usr/bin/env python3
"""
prep_yosys_src.py -- make a Yosys-readable copy of rtl/ in build/syn_src/.

Yosys 0.33's SystemVerilog reader doesn't support a few constructs we use.
This rewrites them WITHOUT changing behaviour (Design Compiler and VCS read
rtl/ directly and don't need this):
  * `module m import pkg::*;`       -> package names written as hac_pkg::NAME
  * size/type casts  N'(x)          -> (x)   (assignment truncates the same way)
  * struct patterns '{a: x, b: y}   -> {x, y} (fields are written in order)
  * functions with several `return` -> single assignment to the function name
  * packed array of structs hb[i]   -> flat vector hb[11*i +: 11]
`make syn-check` re-runs the whole regression on this copy to prove it is
equivalent (it must print IDENTICAL RESULTS).
"""
import glob
import os
import re
import shutil

HW = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC, DST = os.path.join(HW, "rtl"), os.path.join(HW, "build", "syn_src")


def main():
    shutil.rmtree(DST, ignore_errors=True)
    os.makedirs(DST)
    for p in glob.glob(os.path.join(SRC, "*.sv")):
        shutil.copy(p, DST)
    shutil.copy(os.path.join(HW, "syn", "hac_core_wrap.sv"), DST)
    os.chdir(DST)

    # 1. functions in the package: single assignment instead of return
    s = open("hac_pkg.sv").read()
    s = s.replace("return (c == CH_SPACE) || (c == CH_TAB) || (c == CH_LF) || (c == CH_CR);",
                  "is_ws = (c == CH_SPACE) || (c == CH_TAB) || (c == CH_LF) || (c == CH_CR);")
    s = s.replace("return (c >= CH_0) && (c <= CH_9);", "is_digit = (c >= CH_0) && (c <= CH_9);")
    open("hac_pkg.sv", "w").write(s)

    # 2. qualify package names instead of `import hac_pkg::*`
    names = set(re.findall(r"localparam\s+(?:int|logic\s*\[[^\]]*\])\s+(\w+)", s))
    names |= set(re.findall(r"}\s*(\w+)\s*;", s))
    names |= set(re.findall(r"\b([A-Z][A-Z0-9_]+)\s*=\s*\d", s))
    names |= set(re.findall(r"function automatic logic (\w+)", s))
    pat = re.compile(r"(?<![\w:])(" + "|".join(sorted(names, key=len, reverse=True)) + r")\b")
    for p in glob.glob("*.sv"):
        if p == "hac_pkg.sv":
            continue
        t = open(p).read().replace("  import hac_pkg::*;\n", "")
        out = []
        for line in t.split("\n"):
            code, sep, com = line.partition("//")
            out.append(pat.sub(r"hac_pkg::\1", code) + sep + com)
        t = "\n".join(out)
        # 3. casts and 4. struct patterns
        t = re.sub(r"(?:\b[\w:]+|\([^()]*\))'\(", "(", t)
        t = re.sub(r"'\{((?:\s*\w+\s*:[^,{}]+,?)+)\}",
                   lambda m: "{" + ", ".join(re.sub(r"^\s*\w+\s*:\s*", "", x).strip()
                                             for x in m.group(1).split(",")) + "}", t)
        open(p, "w").write(t)

    # 5. flat beat buffer in the frontend
    t = open("token_detokenizer.sv").read()
    t = t.replace("hac_pkg::hac_beat_t [MAX_BEATS-1:0]", "logic [MAX_BEATS*11-1:0]")
    for v in ("load_beats", "hb"):
        t = re.sub(r"\b%s\[([^\]]+)\]" % v, lambda m, v=v: "%s[11*(%s) +: 11]" % (v, m.group(1)), t)
    open("token_detokenizer.sv", "w").write(t)

    # 6. parser functions without early returns
    t = open("json_tool_parser.sv").read()
    a = t.index("  function automatic field_e decode_top_key")
    b = t.index("endfunction", t.index("validate_packet")) + len("endfunction")
    t = t[:a] + PARSER_FUNCS + t[b:]
    open("json_tool_parser.sv", "w").write(t)
    print("wrote", DST)


PARSER_FUNCS = """  function automatic field_e decode_top_key(input logic [hac_pkg::KW_W-1:0] s, input logic [4:0] len);
    decode_top_key = FLD_NONE;
    if (len <= 5'd16 && s == hac_pkg::KW_NAME)      decode_top_key = FLD_NAME;
    if (len <= 5'd16 && s == hac_pkg::KW_ARGUMENTS) decode_top_key = FLD_ARGUMENTS;
  endfunction

  function automatic field_e decode_arg_key(input logic [hac_pkg::KW_W-1:0] s, input logic [4:0] len);
    decode_arg_key = FLD_NONE;
    if (len <= 5'd16 && s == hac_pkg::KW_SENSOR_ID) decode_arg_key = FLD_SENSOR_ID;
    if (len <= 5'd16 && s == hac_pkg::KW_CAMERA_ID) decode_arg_key = FLD_CAMERA_ID;
    if (len <= 5'd16 && s == hac_pkg::KW_MOTOR_ID)  decode_arg_key = FLD_MOTOR_ID;
    if (len <= 5'd16 && s == hac_pkg::KW_SPEED)     decode_arg_key = FLD_SPEED;
  endfunction

  function automatic hac_pkg::tool_op_e decode_tool_name(input logic [hac_pkg::KW_W-1:0] s, input logic [4:0] len);
    decode_tool_name = hac_pkg::OP_NONE;
    if (len <= 5'd16 && s == hac_pkg::KW_READ_TEMPERATURE) decode_tool_name = hac_pkg::OP_READ_TEMP;
    if (len <= 5'd16 && s == hac_pkg::KW_CAPTURE_IMAGE)    decode_tool_name = hac_pkg::OP_CAPTURE_IMG;
    if (len <= 5'd16 && s == hac_pkg::KW_SET_MOTOR_SPEED)  decode_tool_name = hac_pkg::OP_SET_MOTOR;
  endfunction

  function automatic hac_pkg::hac_err_e validate_packet(
    input logic fe_err, input state_e st, input hac_pkg::hac_err_e cur_err,
    input hac_pkg::tool_op_e op, input logic s_name, input logic s_sensor,
    input logic s_camera, input logic s_motor, input logic s_speed);
    if (fe_err)                            validate_packet = hac_pkg::ERR_UNKNOWN_TOKEN;
    else if (cur_err != hac_pkg::ERR_NONE) validate_packet = cur_err;
    else if (st != S_WAIT_END)             validate_packet = hac_pkg::ERR_BAD_JSON;
    else if (!s_name)                      validate_packet = hac_pkg::ERR_BAD_JSON;
    else if (op == hac_pkg::OP_READ_TEMP)
      validate_packet = !s_sensor ? hac_pkg::ERR_MISSING_ARG :
                        (s_camera || s_motor || s_speed) ? hac_pkg::ERR_BAD_JSON : hac_pkg::ERR_NONE;
    else if (op == hac_pkg::OP_CAPTURE_IMG)
      validate_packet = !s_camera ? hac_pkg::ERR_MISSING_ARG :
                        (s_sensor || s_motor || s_speed) ? hac_pkg::ERR_BAD_JSON : hac_pkg::ERR_NONE;
    else if (op == hac_pkg::OP_SET_MOTOR)
      validate_packet = !(s_motor && s_speed) ? hac_pkg::ERR_MISSING_ARG :
                        (s_sensor || s_camera) ? hac_pkg::ERR_BAD_JSON : hac_pkg::ERR_NONE;
    else                                   validate_packet = hac_pkg::ERR_UNKNOWN_TOOL;
  endfunction"""

if __name__ == "__main__":
    main()
