#!/usr/bin/env python3
"""Summarize the Yosys reports in build/syn/ into build/syn/yosys_summary.md."""
import os
import re

HW = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(HW, "build", "syn")


def last_stat(text):
    """The flattened design's cell list is the last 'Number of cells' block."""
    return text[text.rfind("Number of cells"):]


def row(top):
    f = last_stat(open(os.path.join(D, f"fpga_{top}.rpt")).read())
    g = lambda k: sum(int(x) for x in re.findall(r"\s%s\s+(\d+)" % k, f))   # noqa: E731
    luts = sum(g(f"LUT{i}") for i in range(1, 7))
    ffs = sum(g(k) for k in ("FDCE", "FDPE", "FDRE", "FDSE"))
    a = open(os.path.join(D, f"gates_{top}.rpt")).read()
    cells = re.findall(r"\s+\$_(\w+)_\s+(\d+)", last_stat(a.split("transistors")[0]))
    dff = sum(int(n) for k, n in cells if "DFF" in k)
    gates = sum(int(n) for k, n in cells if "DFF" not in k)
    tr = re.search(r"transistors:\s+(\d+)", a)
    lp = re.search(r"\(length=(\d+)\)", a)
    return (luts, ffs, g("CARRY4"), gates, dff, tr.group(1) if tr else "?", lp.group(1) if lp else "?")


def main():
    L = ["# Yosys synthesis (estimates; use Design Compiler for the reported area/Fmax)", "",
         "| Design | LUTs (xc7) | FFs (xc7) | CARRY4 | 2-input gates | flip-flops | est. transistors | longest path (gate levels) |",
         "|---|---|---|---|---|---|---|---|"]
    for top, label in (("hac_core_wrap", "HAC core (functional ports only)"),
                       ("hac_top", "hac_top incl. all instrumentation counters")):
        L.append(f"| {label} | " + " | ".join(str(x) for x in row(top)) + " |")
    L += ["", "Gate levels are an upper bound: Yosys maps 32-bit adders as ripple-carry chains,",
          "which DC replaces with faster adders. Fmax must come from `make fmax` (DC)."]
    md = "\n".join(L) + "\n"
    open(os.path.join(D, "yosys_summary.md"), "w").write(md)
    print(md)


if __name__ == "__main__":
    main()
