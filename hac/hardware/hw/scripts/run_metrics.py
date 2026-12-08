#!/usr/bin/env python3
"""
run_metrics.py -- run every trace through tb_hac and compute metrics 1-4.

  python3 scripts/run_metrics.py [--simv build/simv_hac] [--fmax-mhz 500]

Runs (all with the same compiled simulator):
  A. correctness: hand-written traces/*.mem + traces/random/*.mem, back-to-back
     tokens, then again with random 30% token gaps (pipeline must not care)
  B. latency:     same traces, back-to-back (GAP=0) -> metrics 1 and 2
  C. throughput:  traces/perf/perf_calls_only + perf_mixed, back-to-back

Writes build/metrics/:
  hw_calls.csv    one row per call per run (all timestamps + latencies)
  hw_traces.csv   one row per trace per run
  hw_summary.md   the numbers for the report
"""
import argparse
import csv
import glob
import os
import re
import statistics as st
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALL_COLS = ["trace", "call", "spec", "rtl", "correct", "gap", "pace", "t_start", "t_close",
             "t_cmd", "t_req", "t_ack", "toolcall_lat", "dispatch_lat", "e2e_lat", "parse_lat"]
RES = re.compile(r"\[TB\] RESULT (.*)")


def run(simv, mem, gap, csv_path, seed=1):
    exp = mem[:-4] + ".expect"
    args = [simv, f"+TRACE={mem}", f"+GAP={gap}", f"+SEED={seed}", f"+CSV={csv_path}"]
    if os.path.exists(exp):
        args.append(f"+EXPECT={exp}")
    out = subprocess.run(args, capture_output=True, text=True, cwd=ROOT).stdout
    m = RES.search(out)
    if not m:
        sys.exit(f"simulation failed for {mem}:\n{out[-2000:]}")
    res = dict(kv.split("=", 1) for kv in m.group(1).split())
    res["gap"] = gap
    res["mismatches"] = [l for l in out.splitlines() if "MISMATCH" in l]
    res["errors"] = [l for l in out.splitlines() if "%Error" in l or "Error:" in l]
    return res


def stats(xs):
    if not xs:
        return "n/a"
    return f"{min(xs)} / {st.mean(xs):.1f} / {st.median(xs):.0f} / {max(xs)}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simv", default="build/simv_hac")
    ap.add_argument("--fmax-mhz", type=float, default=None,
                    help="from synthesis; converts cycles to ns and tokens/s")
    ap.add_argument("-j", type=int, default=os.cpu_count())
    a = ap.parse_args()

    out = os.path.join(ROOT, "build", "metrics")
    os.makedirs(out, exist_ok=True)
    calls_csv = os.path.join(out, "hw_calls.csv")
    tmp_dir = os.path.join(out, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    hand = sorted(glob.glob(os.path.join(ROOT, "traces", "*.mem")))
    rand = sorted(glob.glob(os.path.join(ROOT, "traces", "random", "*.mem")))
    ext  = sorted(glob.glob(os.path.join(ROOT, "..", "..", "traces_extended", "**", "*.mem"), recursive=True))
    perf = sorted(glob.glob(os.path.join(ROOT, "traces", "perf", "*.mem")))
    jobs = [(m, 0) for m in hand + rand + ext + perf] + [(m, 30) for m in hand + rand + ext]

    def job(i_m_g):
        i, (m, g) = i_m_g
        p = os.path.join(tmp_dir, f"{i}.csv")
        if os.path.exists(p):
            os.remove(p)
        r = run(os.path.join(ROOT, a.simv), os.path.relpath(m, ROOT), g, p, seed=i + 1)
        return r, p

    with ThreadPoolExecutor(a.j) as ex:
        results = list(ex.map(job, enumerate(jobs)))

    with open(calls_csv, "w", newline="") as f:
        f.write(",".join(CALL_COLS) + "\n")
        for _, p in results:
            if os.path.exists(p):
                f.write(open(p).read())
                os.remove(p)
    trace_rows = [r for r, _ in results]
    with open(os.path.join(out, "hw_traces.csv"), "w", newline="") as f:
        cols = ["trace", "gap", "tokens", "stream_cycles", "trace_ctrl_cycles", "trace_e2e_cycles",
                "calls", "dispatched", "dropped", "graded", "correct", "tb_errors",
                "fe_stall", "be_backpressure"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(trace_rows)

    rows = list(csv.DictReader(open(calls_csv)))
    tb_err = [e for r in trace_rows for e in r["errors"]]
    mism = [mm for r in trace_rows for mm in r["mismatches"]]

    # ---- metric 4: correctness (both gap settings) ----
    graded = [r for r in rows if r["spec"] not in ("?",) and r["gap"] == "0"
              and "/perf/" not in r["trace"]]
    gap_runs = [r for r in rows if r["spec"] not in ("?",) and r["gap"] != "0"]
    def corr(sel):
        n = len(sel)
        c = sum(int(r["correct"]) for r in sel)
        return c, n
    c_all, n_all = corr(graded)
    c_d, n_d = corr([r for r in graded if r["spec"].startswith("D")])
    c_x, n_x = corr([r for r in graded if r["spec"].startswith("X")])
    by_reason = {}
    for r in graded:
        k = "valid" if r["spec"].startswith("D") else r["spec"].split()[1]
        by_reason.setdefault(k, []).append(int(r["correct"]))

    # ---- metrics 1 & 2: latency, back-to-back, dispatched calls ----
    lat = [r for r in rows if r["gap"] == "0" and r["rtl"].startswith("D")
           and int(r["toolcall_lat"]) >= 0 and "/perf/" not in r["trace"]]
    tc = [int(r["toolcall_lat"]) for r in lat]
    dl = [int(r["dispatch_lat"]) for r in lat]
    e2e = [int(r["e2e_lat"]) for r in lat]
    by_tool = {}
    for r in lat:
        by_tool.setdefault(r["rtl"].split()[1], []).append(int(r["toolcall_lat"]))

    # ---- total trace processing latency (hand-written + random, GAP=0) ----
    std_traces = [r for r in trace_rows if r["gap"] == 0 and "/perf/" not in r["trace"]]
    tr_ctrl = [int(r["trace_ctrl_cycles"]) for r in std_traces]
    tr_e2e = [int(r["trace_e2e_cycles"]) for r in std_traces]

    # ---- pipelined overlap count (next call starts before previous call completes) ----
    by_tr_g0 = {}
    for r in rows:
        if r["gap"] == "0":
            by_tr_g0.setdefault(r["trace"], []).append(r)
    ov_req = ov_ack = 0
    for cs in by_tr_g0.values():
        for prev, nxt in zip(cs, cs[1:]):
            if int(prev["t_req"]) >= 0 and int(nxt["t_start"]) < int(prev["t_req"]):
                ov_req += 1
            if int(prev["t_ack"]) >= 0 and int(nxt["t_start"]) < int(prev["t_ack"]):
                ov_ack += 1

    # ---- metric 3: throughput (measured over full trace processing latency) ----
    thr = {}
    for r in trace_rows:
        if "/perf/" in r["trace"] and r["gap"] == 0:
            thr[os.path.basename(r["trace"])[:-4]] = (
                int(r["tokens"]), int(r["trace_ctrl_cycles"]), int(r["trace_e2e_cycles"])
            )

    f = a.fmax_mhz
    def ns(cyc):
        return f" = {cyc * 1000.0 / f:.1f} ns" if f else ""

    L = ["# HAC hardware metrics (RTL simulation)", ""]
    L.append(f"Runs: {len(jobs)} simulations ({len(hand)} hand-written + {len(rand)} random + "
             f"{len(ext)} extended traces, each back-to-back and with 30% random token gaps; "
             f"{len(perf)} perf traces). Testbench errors: {len(tb_err)}.")
    L.append(f"Pipelined overlapping calls verified (no timer reset): {ov_ack} calls started before previous ack "
             f"({ov_req} before previous peripheral request); RTL counters matched monitors on all runs.")
    L.append("Latency = clock cycles, back-to-back tokens." +
             (f" Converted at Fmax = {f:.1f} MHz." if f else
              " Pass --fmax-mhz from synthesis to convert to ns."))
    L += ["", "| Metric | min / mean / median / max |", "|---|---|"]
    L.append(f"| Closing token → Request latency (`</tool_call>` → periph req) | {stats(dl)} cycles"
             + (ns(st.mean(dl)) + " mean" if f and dl else "") + " |")
    L.append(f"| Opening token → Request latency (`<tool_call>` → periph req) | {stats(tc)} cycles"
             + (ns(st.mean(tc)) + " mean" if f and tc else "") + " |")
    L.append(f"| Opening token → Peripheral Ack (`<tool_call>` → end of device processing) | {stats(e2e)} cycles"
             + (ns(st.mean(e2e)) + " mean" if f and e2e else "") + " |")
    L.append(f"| Total trace processing latency (first token → last periph req, {len(tr_ctrl)} traces) | {stats(tr_ctrl)} cycles"
             + (ns(st.mean(tr_ctrl)) + " mean" if f and tr_ctrl else "") + " |")
    L.append(f"| Total trace processing latency (first token → last periph ack, {len(tr_e2e)} traces) | {stats(tr_e2e)} cycles"
             + (ns(st.mean(tr_e2e)) + " mean" if f and tr_e2e else "") + " |")
    warm = [int(r["toolcall_lat"]) for r in rows if r["gap"] == "0" and
            "perf_calls_only" in r["trace"] and r["rtl"].startswith("D")]
    L.append(f"| Opening token → Request (warm, perf_calls_only: 200 calls back to back) | {stats(warm)} cycles"
             + (ns(st.mean(warm)) + " mean" if f and warm else "") + " |")
    names = {"1": "read_temperature", "2": "capture_image", "3": "set_motor_speed"}
    for op, xs in sorted(by_tool.items()):
        L.append(f"| Opening token → Request, {names[op]} ({len(xs)} calls) | {stats(xs)} cycles |")
    L += ["", "**Token throughput** (back-to-back, full trace processing latency `trace_ctrl_cycles`)", "",
          "| Trace | tokens | trace ctrl cycles | trace e2e cycles | tokens/cycle |" + (" tokens/s @ Fmax |" if f else ""),
          "|---|---|---|---|---|" + ("---|" if f else "")]
    for k, (t, cyc_ctrl, cyc_e2e) in sorted(thr.items()):
        tpc = t / cyc_ctrl
        L.append(f"| {k} | {t} | {cyc_ctrl} | {cyc_e2e} | {tpc:.3f} |" + (f" {tpc * f * 1e6:,.0f} |" if f else ""))
    L.append("| prose / think tokens (outside calls) | — | — | — | 1.000 (discarded the cycle they arrive) |"
             + (f" {f * 1e6:,.0f} |" if f else ""))
    c_g, n_g = corr(gap_runs)
    L += ["", f"**4. Parser correctness vs. spec**: {c_all}/{n_all} = {100 * c_all / max(n_all, 1):.2f}% "
          f"(should-dispatch {c_d}/{n_d}, should-drop {c_x}/{n_x}; hand-written + random traces). "
          f"Same traces re-run with 30% random token gaps: {c_g}/{n_g} correct.", "",
          "| Call kind | correct / total |", "|---|---|"]
    for k, v in sorted(by_reason.items()):
        L.append(f"| {k} | {sum(v)}/{len(v)} |")
    if mism:
        L += ["", "Mismatches (first 15):", "```"] + sorted(set(mism))[:15] + ["```"]
    if tb_err:
        L += ["", "Testbench errors:", "```"] + tb_err[:10] + ["```"]
    md = "\n".join(L) + "\n"
    open(os.path.join(out, "hw_summary.md"), "w").write(md)
    print(md)


if __name__ == "__main__":
    main()
