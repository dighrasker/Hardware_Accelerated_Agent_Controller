

#!/usr/bin/env python3
"""
run_baseline.py -- run the software baseline on every trace, grade it against
the same spec as the RTL, and compare against the hardware results.

Default traces: ../hardware/hw/traces/*.mem, traces/random/*.mem,
                traces/perf/*.mem
Custom traces:  --trace-dir ../traces_extended

Output:
    build/sw_calls.csv
    build/sw_summary.md
    build/sw_traces.csv

Original suite also generates build/compare.md when HW metrics exist.
"""

import argparse
import csv
import glob
import json
import os
import statistics as st
import subprocess
import sys

from concurrent.futures import ThreadPoolExecutor

SW = os.path.dirname(os.path.abspath(__file__))
HAC = os.path.dirname(SW)
HW = os.path.join(HAC, "hardware", "hw")

sys.path.insert(0, os.path.join(HW, "scripts"))
import expected_calls as ec


def se_script(gem5):
    for p in (
        "configs/deprecated/example/se.py",
        "configs/example/se.py"
    ):
        if os.path.exists(os.path.join(gem5, p)):
            return os.path.join(gem5, p)

    sys.exit(f"cannot find se.py under {gem5}/configs")


def run_one(a, mem, out_csv):
    vocab = os.path.join(HAC, "tokenizer", "decoder_vocab.bin")

    if a.mode == "native":
        cmd = [
            os.path.join(SW, "controller_test"),
            mem,
            vocab,
            "--benchmark",
            "--csv",
            out_csv
        ]

    else:
        name = os.path.basename(mem)[:-4]

        cmd = [
            os.path.join(a.gem5, "build", "ARM", "gem5.opt"),
            "-q",
            f"--outdir={os.path.join(SW, 'build', 'm5out', name)}",
            se_script(a.gem5),
            f"--cpu-type={a.cpu_type}",
            f"--cpu-clock={a.cpu_ghz}GHz",
            "--caches",
            "--l2cache",
            "-c",
            os.path.join(SW, "controller_test.arm64.gem5"),
            "-o",
            f"{mem} {vocab} --benchmark --csv {out_csv}"
        ]

    r = subprocess.run(cmd, capture_output=True, text=True)

    if r.returncode != 0 or not os.path.exists(out_csv):
        sys.exit(
            f"FAILED: {' '.join(cmd)}\n"
            f"{r.stdout[-1500:]}\n"
            f"{r.stderr[-1500:]}"
        )


def stats(xs, unit):
    if not xs:
        return "n/a"

    return (
        f"{min(xs):.0f} / "
        f"{st.mean(xs):.1f} / "
        f"{st.median(xs):.0f} / "
        f"{max(xs):.0f} {unit}"
    )


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    ap.add_argument(
        "--mode",
        choices=["native", "gem5"],
        default="native"
    )
    ap.add_argument(
        "--gem5",
        default=os.path.expanduser("~/gem5")
    )
    ap.add_argument("--cpu-ghz", type=float, default=2.0)
    ap.add_argument("--cpu-type", default="ArmO3CPU")
    ap.add_argument("--hw-fmax-mhz", type=float, default=None)
    ap.add_argument(
        "--tokenizer",
        default=os.path.join(HAC, "tokenizer", "tokenizer.json")
    )
    ap.add_argument("-j", type=int, default=os.cpu_count())

    # NEW: custom trace directory
    ap.add_argument(
        "--trace-dir",
        default=None,
        help="Directory of .mem traces (e.g. ../traces_extended)"
    )

    a = ap.parse_args()

    # ---------------------------------------------------------
    # Trace discovery
    # ---------------------------------------------------------

    if a.trace_dir:
        hand = sorted(
            glob.glob(
                os.path.join(
                    os.path.abspath(a.trace_dir),
                    "*.mem"
                )
            )
        )
        rand = []
        perf = []

    else:
        hand = sorted(
            glob.glob(os.path.join(HW, "traces", "*.mem"))
        )
        rand = sorted(
            glob.glob(os.path.join(HW, "traces", "random", "*.mem"))
        )
        perf = sorted(
            glob.glob(os.path.join(HW, "traces", "perf", "*.mem"))
        )

    traces = hand + rand + perf

    if not traces:
        sys.exit("No .mem traces found")

    print(
        f"Running {len(traces)} traces "
        f"({a.mode}, {a.cpu_type})...",
        flush=True
    )

    # ---------------------------------------------------------
    # Execute traces
    # ---------------------------------------------------------

    bdir = os.path.join(SW, "build", "tmp")
    os.makedirs(bdir, exist_ok=True)

    outs = [
        os.path.join(bdir, f"{i}.csv")
        for i in range(len(traces))
    ]

    for o in outs:
        if os.path.exists(o):
            os.remove(o)

    with ThreadPoolExecutor(a.j) as ex:
        list(
            ex.map(
                lambda t: run_one(a, *t),
                zip(traces, outs)
            )
        )

    # ---------------------------------------------------------
    # Collect CSV results
    # ---------------------------------------------------------

    rows = []
    trace_rows = {}

    for o in outs:
        with open(o) as f:
            for r in csv.reader(f):
                if r[0] == "TRACE":
                    trace_rows[r[1]] = (
                        int(r[2]),
                        int(r[3])
                    )
                else:
                    rows.append(r)

        os.remove(o)

    with open(
        os.path.join(SW, "build", "sw_calls.csv"),
        "w"
    ) as f:
        f.write(
            "kind,trace,call,start_tok,outcome,"
            "t_start,t_close,t_req,t_done\n"
        )

        for r in rows:
            f.write(",".join(r) + "\n")

    ghz = a.cpu_ghz if a.mode == "gem5" else None
    unit = "ns" if a.mode == "native" else "ns (gem5)"

    # ---------------------------------------------------------
    # Correctness against reference specification
    # ---------------------------------------------------------

    from tokenizers import Tokenizer

    tk = Tokenizer.from_file(a.tokenizer)

    decode = lambda ids: tk.decode(
        ids,
        skip_special_tokens=False
    )

    by_trace = {}

    for r in rows:
        by_trace.setdefault(r[1], {})[int(r[3])] = r

    correct = 0
    total = 0
    spurious = 0

    by_kind = {}
    mism = []

    lat_tc = []
    lat_dl = []

    for mem in hand + rand:
        with open(mem) as f:
            toks = [int(x, 16) for x in f.read().split()]

        sw = by_trace.get(mem, {})
        spec = ec.expected_indexed(toks, decode)

        spec_idx = {i for i, _ in spec}

        for i, e in spec:
            total += 1

            want = ec.fmt(e)
            got = (
                sw[i][4]
                if i in sw
                else "X (no call seen)"
            )

            ok = (
                got == want
                if e[0] == "D"
                else got.startswith("X")
            )

            correct += ok

            k = "valid" if e[0] == "D" else e[1]
            by_kind.setdefault(k, []).append(ok)

            if not ok:
                mism.append(
                    f"{os.path.relpath(mem, HW)} "
                    f"tok {i}: spec='{want}' sw='{got}'"
                )

            if ok and e[0] == "D":
                r = sw[i]

                lat_tc.append(
                    int(r[7]) - int(r[5])
                )

                lat_dl.append(
                    int(r[7]) - int(r[6])
                )

        for i, r in sw.items():
            if i not in spec_idx:
                spurious += 1

                if r[4].startswith("D"):
                    total += 1

                    by_kind.setdefault(
                        "spurious", []
                    ).append(False)

                    mism.append(
                        f"{os.path.relpath(mem, HW)} "
                        f"tok {i}: spurious dispatch '{r[4]}'"
                    )

    # ---------------------------------------------------------
    # Warm-call metrics (original performance suite)
    # ---------------------------------------------------------

    warm_tc = []
    warm_dl = []

    for mem in perf:
        if not mem.endswith("perf_calls_only.mem"):
            continue

        for r in by_trace.get(mem, {}).values():
            if r[4].startswith("D"):
                warm_tc.append(
                    int(r[7]) - int(r[5])
                )
                warm_dl.append(
                    int(r[7]) - int(r[6])
                )

    def cyc(ns_list):
        return [x * ghz for x in ns_list] if ghz else None

    # ---------------------------------------------------------
    # Summary report
    # ---------------------------------------------------------

    L = [
        f"# Software baseline metrics ({a.mode}" +
        (
            f", {a.cpu_type} @ {a.cpu_ghz} GHz"
            if a.mode == "gem5"
            else ", HOST CPU -- flow check only, "
                 "not the baseline numbers"
        ) + ")",
        "",
        "| Metric | min / mean / median / max |",
        "|---|---|",
        f"| 1. Tool-call latency "
        f"(`<tool_call>` → dispatch) | "
        f"{stats(lat_tc, unit)} |",
        f"| 2. Dispatch latency "
        f"(`</tool_call>` → dispatch) | "
        f"{stats(lat_dl, unit)} |",
        f"| 1. warm (perf_calls_only) | "
        f"{stats(warm_tc, unit)} |",
        f"| 2. warm (perf_calls_only) | "
        f"{stats(warm_dl, unit)} |"
    ]

    if ghz:
        L.append(
            f"| 1. in CPU cycles | "
            f"{stats(cyc(lat_tc), 'cycles')} |"
        )
        L.append(
            f"| 2. in CPU cycles | "
            f"{stats(cyc(lat_dl), 'cycles')} |"
        )
        L.append(
            f"| 1. warm, in CPU cycles | "
            f"{stats(cyc(warm_tc), 'cycles')} |"
        )
        L.append(
            f"| 2. warm, in CPU cycles | "
            f"{stats(cyc(warm_dl), 'cycles')} |"
        )

    L += [
        "",
        "**3. Throughput**",
        "",
        "| Trace | tokens | time | tokens/s |",
        "|---|---|---|---|"
    ]

    thr = {}

    # NEW: report throughput for all extended traces
    throughput_traces = traces if a.trace_dir else perf

    for mem in throughput_traces:
        n, t = trace_rows[mem]

        tps = n / (t * 1e-9) if t > 0 else 0.0

        name = os.path.basename(mem)[:-4]
        thr[name] = tps

        L.append(
            f"| {name} | {n} | {t:,} ns | "
            f"{tps:,.0f} |"
        )

    L += [
        "",
        f"**4. Correctness vs. spec**: "
        f"{correct}/{total} = "
        f"{100 * correct / max(total, 1):.2f}%"
        f"  (calls the SW captured that the spec "
        f"doesn't count: {spurious})",
        "",
        "| Call kind | correct / total |",
        "|---|---|"
    ]

    for k, v in sorted(by_kind.items()):
        L.append(
            f"| {k} | {sum(v)}/{len(v)} |"
        )

    if mism:
        L += [
            "",
            f"Mismatches ({len(mism)}, first 15):",
            "```"
        ] + mism[:15] + ["```"]

    md = "\n".join(L) + "\n"

    with open(
        os.path.join(SW, "build", "sw_summary.md"),
        "w"
    ) as f:
        f.write(md)

    print(md)

    # ---------------------------------------------------------
    # NEW: Per-trace summary CSV
    # ---------------------------------------------------------

    with open(
        os.path.join(SW, "build", "sw_traces.csv"),
        "w",
        newline=""
    ) as f_out:

        writer = csv.writer(f_out)

        writer.writerow([
            "trace",
            "tokens",
            "trace_ns",
            "tokens_per_second",
            "expected_dispatches",
            "actual_dispatches",
            "dispatch_count_match",
            "mean_dispatch_latency_ns"
        ])

        for mem in traces:
            n, t = trace_rows[mem]

            records = list(
                by_trace.get(mem, {}).values()
            )

            dispatched = [
                r for r in records
                if r[4].startswith("D")
            ]

            latencies = [
                int(r[7]) - int(r[6])
                for r in dispatched
            ]

            json_path = os.path.splitext(mem)[0] + ".json"
            expected = None

            if os.path.exists(json_path):
                with open(json_path) as jf:
                    metadata = json.load(jf)

                expected = metadata.get(
                    "expected_dispatch_count"
                )

            writer.writerow([
                os.path.basename(mem)[:-4],
                n,
                t,
                f"{n / (t * 1e-9):.2f}" if t else "",
                expected if expected is not None else "",
                len(dispatched),
                (
                    int(expected == len(dispatched))
                    if expected is not None
                    else ""
                ),
                (
                    f"{st.mean(latencies):.2f}"
                    if latencies
                    else ""
                )
            ])

    print("Per-trace results: build/sw_traces.csv")

    # ---------------------------------------------------------
    # Hardware vs software comparison
    # ---------------------------------------------------------

    # Extended traces have not yet been run on the RTL.
    # Do not compare unrelated workloads.
    if a.trace_dir:
        print(
            "Custom trace set: skipping HW comparison "
            "(different workloads)."
        )
        return

    hw_csv = os.path.join(
        HW, "build", "metrics", "hw_calls.csv"
    )
    hw_tr = os.path.join(
        HW, "build", "metrics", "hw_traces.csv"
    )

    if not os.path.exists(hw_csv):
        print(
            "(run `make metrics` in hardware/hw "
            "to get the HW vs SW comparison)"
        )
        return

    hrows = [
        r for r in csv.DictReader(open(hw_csv))
        if r["gap"] == "0"
        and r["rtl"].startswith("D")
        and "/perf/" not in r["trace"]
    ]

    h_tc = [int(r["toolcall_lat"]) for r in hrows]
    h_dl = [int(r["dispatch_lat"]) for r in hrows]

    h_thr = {
        os.path.basename(r["trace"])[:-4]:
        int(r["tokens"]) /
        int(r.get("trace_ctrl_cycles") or r["stream_cycles"])
        for r in csv.DictReader(open(hw_tr))
        if "/perf/" in r["trace"] and r["gap"] == "0"
    }

    f = a.hw_fmax_mhz

    C = [
        f"# HAC vs. software baseline ({a.mode})",
        "",
        "Means over all correctly dispatched calls. " +
        (
            f"HW converted at Fmax = {f:.0f} MHz."
            if f
            else "Pass --hw-fmax-mhz (from `make fmax`) "
                 "to convert HW cycles to ns."
        ),
        ""
    ]

    if a.mode == "native":
        C += [
            "**Native mode uses host-CPU timings: "
            "do not report these ratios.**",
            ""
        ]

    C += [
        "| Metric | HAC (RTL) | Software | Speedup |",
        "|---|---|---|---|"
    ]

    hw_warm = [
        r for r in csv.DictReader(open(hw_csv))
        if r["gap"] == "0"
        and r["rtl"].startswith("D")
        and "perf_calls_only" in r["trace"]
    ]

    hw_wtc = [int(r["toolcall_lat"]) for r in hw_warm]
    hw_wdl = [int(r["dispatch_lat"]) for r in hw_warm]

    for name, hc, sns in (
        ("Tool-call latency (per-trace runs)", h_tc, lat_tc),
        ("Dispatch latency (per-trace runs)", h_dl, lat_dl),
        ("Tool-call latency (warm, 200 calls)", hw_wtc, warm_tc),
        ("Dispatch latency (warm, 200 calls)", hw_wdl, warm_dl)
    ):
        hcm = st.mean(hc)
        snm = st.mean(sns) if sns else float("nan")

        hns = hcm * 1000 / f if f else None

        sw_txt = f"{snm:,.0f} ns" + (
            f" ({snm * ghz:,.0f} cyc)"
            if ghz else ""
        )

        C.append(
            f"| {name} | {hcm:.1f} cyc" +
            (f" = {hns:.1f} ns" if f else "") +
            f" | {sw_txt} | " +
            (f"{snm / hns:,.0f}x" if f else "needs Fmax") +
            " |"
        )

    for k in sorted(h_thr):
        hw_tps = h_thr[k] * f * 1e6 if f else None

        C.append(
            f"| Throughput, {k} | {h_thr[k]:.3f} tok/cyc" +
            (
                f" = {hw_tps:,.0f} tok/s"
                if f else ""
            ) +
            f" | {thr.get(k, 0):,.0f} tok/s | " +
            (
                f"{hw_tps / thr[k]:,.1f}x"
                if f and thr.get(k)
                else "needs Fmax"
            ) +
            " |"
        )

    with open(
        os.path.join(SW, "build", "compare.md"),
        "w"
    ) as f_out:
        f_out.write("\n".join(C) + "\n")

    print("\n".join(C))


if __name__ == "__main__":
    main()
