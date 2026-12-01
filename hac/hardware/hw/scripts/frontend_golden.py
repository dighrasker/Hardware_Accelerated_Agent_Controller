#!/usr/bin/env python3
"""
frontend_golden.py -- reference model of token_detokenizer.sv.

Reads a .mem trace and the ROM (build/token_rom.json) and writes the exact
beat sequence the frontend must produce, one beat per line:
    S          BEAT_START
    C 7b       BEAT_CHAR with data 0x7b
    E 0 / E 1  BEAT_END with err bit
    A          BEAT_ABORT
tb_frontend.sv compares the RTL's beats against this file line by line.

The rules here are THE spec for the frontend; keep them identical to the RTL.
"""
import argparse
import json
import os

TOK_ENDOFTEXT, TOK_IM_END = 151643, 151645
TOK_TOOL_START, TOK_TOOL_END = 151657, 151658
TOK_THINK_START, TOK_THINK_END = 151667, 151668


def golden(tokens, rom, ignore_in_think=True):
    beats = []
    in_call = in_think = call_err = False
    for t in tokens:
        blind = ignore_in_think and in_think   # only possible when not in_call
        if blind:
            if t == TOK_THINK_END or t in (TOK_IM_END, TOK_ENDOFTEXT):
                in_think = False
            continue
        if t == TOK_TOOL_START:
            if in_call:
                beats.append("A")              # previous call never closed
            beats.append("S")
            in_call, call_err = True, False
        elif in_call:
            if t == TOK_TOOL_END:
                beats.append(f"E {int(call_err)}")
                in_call, call_err = False, False
            elif t in (TOK_IM_END, TOK_ENDOFTEXT):
                beats.append("A")
                in_call, call_err = False, False
            elif t in rom:
                beats.extend(f"C {b:02x}" for b in rom[t])
            else:
                call_err = True                # unknown token inside a call
        else:
            if t == TOK_THINK_START:
                in_think = True
            elif t in (TOK_THINK_END, TOK_IM_END, TOK_ENDOFTEXT):
                in_think = False
    return beats


def read_mem(path):
    with open(path) as f:
        return [int(x, 16) for x in f.read().split()]


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("mem")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--rom", default=os.path.join(root, "build", "token_rom.json"))
    a = ap.parse_args()
    with open(a.rom) as f:
        rom = {int(k): v.encode("ascii") for k, v in json.load(f).items()}
    beats = golden(read_mem(a.mem), rom)
    with open(a.out, "w") as f:
        f.write("".join(b + "\n" for b in beats))


if __name__ == "__main__":
    main()
