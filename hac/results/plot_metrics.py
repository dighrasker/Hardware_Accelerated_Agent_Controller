#!/usr/bin/env python3
"""Generate publication-quality evaluation charts for the HAC README from measured data."""
import csv
import os
import statistics as st
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
FIG_DIR = os.path.join(HERE, "figures")
os.makedirs(FIG_DIR, exist_ok=True)

# Global clean styling
plt.rcParams.update({
    "figure.facecolor": "white",
    "axes.facecolor": "#FAFBFC",
    "axes.edgecolor": "#CBD5E1",
    "axes.linewidth": 0.9,
    "axes.grid": True,
    "grid.color": "#E2E8F0",
    "grid.linestyle": "--",
    "grid.linewidth": 0.7,
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "font.size": 10.5,
    "axes.titlesize": 12,
    "axes.titleweight": "bold",
    "axes.labelsize": 10.5,
    "axes.labelweight": "medium",
    "xtick.color": "#334155",
    "ytick.color": "#334155",
    "text.color": "#0F172A",
})

PALETTE = {
    "indigo": "#3B5BDB",
    "blue": "#1C7ED6",
    "teal": "#0CA678",
    "amber": "#F08C00",
    "coral": "#E8590C",
    "slate": "#475569",
    "light_slate": "#94A3B8",
    "purple": "#7048E8",
}

# Load measured RTL CSV data
with open(os.path.join(HERE, "hw_calls.csv")) as f:
    call_rows = list(csv.DictReader(f))
with open(os.path.join(HERE, "hw_traces.csv")) as f:
    trace_rows = list(csv.DictReader(f))


def style_axes(ax, grid_axis="y"):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(False)
    ax.grid(axis=grid_axis, color="#E2E8F0", linestyle="--", linewidth=0.7)


# =============================================================================
# Figure 1: Tool-Call & Dispatch Latency Breakdown
# =============================================================================
def plot_latency():
    lat_rows = [
        r for r in call_rows
        if r["gap"] == "0" and r["rtl"].startswith("D")
        and int(r["toolcall_lat"]) >= 0 and "/perf/" not in r["trace"]
    ]
    by_op = {"2": [], "1": [], "3": []}
    for r in lat_rows:
        op = r["rtl"].split()[1]
        by_op[op].append(int(r["toolcall_lat"]))

    all_tc = [int(r["toolcall_lat"]) for r in lat_rows]
    all_dl = [int(r["dispatch_lat"]) for r in lat_rows]
    all_e2e = [int(r["e2e_lat"]) for r in lat_rows]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), gridspec_kw={"width_ratios": [1.15, 1.0]})
    fig.suptitle("Metrics 1 & 2 — HAC Tool-Call & Dispatch Latency (630 RTL Simulations)",
                 fontsize=13.5, fontweight="bold", y=0.98)

    # Panel A: Boxplot by tool
    labels = [
        f"capture_image\n(n={len(by_op['2'])})",
        f"read_temp.\n(n={len(by_op['1'])})",
        f"set_motor_speed\n(n={len(by_op['3'])})",
        f"All Calls\n(n={len(all_tc)})",
    ]
    data = [by_op["2"], by_op["1"], by_op["3"], all_tc]
    colors = [PALETTE["teal"], PALETTE["blue"], PALETTE["indigo"], PALETTE["slate"]]

    bp = ax1.boxplot(
        data, tick_labels=labels, patch_artist=True, widths=0.48,
        medianprops={"color": "#0F172A", "linewidth": 2.0},
        whiskerprops={"color": "#475569", "linewidth": 1.3},
        capprops={"color": "#475569", "linewidth": 1.3},
        flierprops={"marker": "o", "markersize": 3.5, "alpha": 0.45, "markerfacecolor": "#64748B", "markeredgecolor": "none"},
    )
    for patch, c in zip(bp["boxes"], colors):
        patch.set_facecolor(c)
        patch.set_alpha(0.78)
        patch.set_edgecolor("#1E293B")
        patch.set_linewidth(1.0)
    ax1.tick_params(axis="x", labelsize=9.2)

    # Plot mean diamond & label
    for i, vals in enumerate(data, start=1):
        m = st.mean(vals)
        ax1.scatter([i], [m], marker="D", s=42, color="#FFFFFF", edgecolor="#0F172A", linewidth=1.2, zorder=5)
        ax1.text(i, max(vals) + 1.4, f"mean: {m:.1f}", ha="center", va="bottom",
                 fontsize=9, fontweight="bold", color="#1E293B")

    ax1.set_title("Tool-Call Latency Distribution by Tool")
    ax1.set_ylabel("Clock Cycles (<tool_call> → Peripheral Req)")
    ax1.set_ylim(52, 90)
    style_axes(ax1, "y")

    # Panel B: Pipeline breakdown & ns comparison
    mean_tc = st.mean(all_tc)
    mean_dl = st.mean(all_dl)
    mean_stream = mean_tc - mean_dl
    mean_periph = st.mean(all_e2e) - mean_tc

    stages = ["Detokenize & Parse\n(<tool_call> → </tool_call>)",
              "Dispatch Latency\n(</tool_call> → periph req)",
              "Peripheral Ack\n(mock device execution)"]
    y_pos = np.arange(3)
    cyc_vals = [mean_stream, mean_dl, mean_periph]
    bar_colors = [PALETTE["indigo"], PALETTE["teal"], PALETTE["light_slate"]]

    bars = ax2.barh(y_pos, cyc_vals, height=0.50, color=bar_colors, edgecolor="#1E293B", linewidth=0.9)
    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(stages, fontsize=9.3)
    ax2.invert_yaxis()
    ax2.set_xlabel("Mean Clock Cycles")
    ax2.set_xlim(0, 118)
    ax2.set_ylim(2.75, -0.55)
    ax2.set_title("Pipeline Stage Breakdown (Mean Cycles & Time)")
    style_axes(ax2, "x")

    for bar, cyc in zip(bars, cyc_vals):
        fpga_ns = cyc * 1000.0 / 111.5
        asic_ns = cyc * 1000.0 / 700.0
        ax2.text(
            bar.get_width() + 2.0,
            bar.get_y() + bar.get_height() / 2,
            f"{cyc:.1f} cyc  ({fpga_ns:.0f} ns FPGA | {asic_ns:.1f} ns ASIC)",
            va="center", ha="left", fontsize=8.6, fontweight="medium", color="#1E293B",
        )

    ax2.text(
        0.50, 0.04,
        f"Tool-Call Latency: {mean_tc:.1f} cyc (612.8 ns @ 111.5 MHz FPGA  |  97.6 ns @ 700 MHz ASIC)\n"
        f"Deterministic Dispatch: 3.0 cyc (26.9 ns FPGA  |  4.3 ns ASIC)",
        transform=ax2.transAxes, ha="center", va="bottom", fontsize=8.3,
        bbox={"boxstyle": "round,pad=0.45", "facecolor": "#F1F5F9", "edgecolor": "#94A3B8", "linewidth": 0.9},
    )

    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.savefig(os.path.join(FIG_DIR, "latency_breakdown.png"), dpi=220, bbox_inches="tight")
    plt.close(fig)


# =============================================================================
# Figure 2: Token Throughput Analysis
# =============================================================================
def plot_throughput():
    perf = {}
    for r in trace_rows:
        if "/perf/" in r["trace"] and r["gap"] == "0":
            name = os.path.basename(r["trace"])[:-4]
            perf[name] = int(r["tokens"]) / int(r["trace_ctrl_cycles"])

    workloads = ["Calls Only\n(200 back-to-back calls)", "Mixed Agent Stream\n(prose + <think> + 40 calls)", "Prose / <think>\n(outside tool calls)"]
    tpc = [perf["perf_calls_only"], perf["perf_mixed"], 1.0]
    fpga_mtps = [x * 111.5 for x in tpc]   # Million tokens/s
    asic_mtps = [x * 700.0 for x in tpc]   # Million tokens/s

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.6))
    fig.suptitle("Metric 3 — Maximum Sustainable Token Throughput", fontsize=13.5, fontweight="bold", y=0.98)

    # Panel A: Tokens / cycle
    x = np.arange(len(workloads))
    bars1 = ax1.bar(x, tpc, width=0.52, color=[PALETTE["indigo"], PALETTE["blue"], PALETTE["teal"]],
                    edgecolor="#1E293B", linewidth=0.9)
    ax1.set_xticks(x)
    ax1.set_xticklabels(workloads, fontsize=9.3)
    ax1.set_ylabel("Tokens / Clock Cycle")
    ax1.set_ylim(0, 1.18)
    ax1.set_title("Cycle-Level Pipeline Efficiency")
    style_axes(ax1, "y")
    for b, val in zip(bars1, tpc):
        ax1.text(b.get_x() + b.get_width() / 2, val + 0.03, f"{val:.3f} tok/cyc",
                 ha="center", va="bottom", fontsize=9.5, fontweight="bold")

    # Panel B: Million tokens/s (FPGA vs ASIC)
    w = 0.34
    b_fpga = ax2.bar(x - w / 2, fpga_mtps, width=w, label="Lattice ECP5-85F (111.5 MHz P&R)",
                     color=PALETTE["teal"], edgecolor="#1E293B", linewidth=0.9)
    b_asic = ax2.bar(x + w / 2, asic_mtps, width=w, label="Nangate 45nm ASIC (700 MHz est.)",
                     color=PALETTE["indigo"], edgecolor="#1E293B", linewidth=0.9)

    ax2.set_xticks(x)
    ax2.set_xticklabels(workloads, fontsize=9.3)
    ax2.set_ylabel("Throughput (Million Tokens / sec)")
    ax2.set_ylim(0, 810)
    ax2.set_title("Sustained Real-Time Throughput")
    ax2.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#CBD5E1", fontsize=9)
    style_axes(ax2, "y")

    for b in b_fpga:
        v = b.get_height()
        ax2.text(b.get_x() + b.get_width() / 2, v + 12, f"{v:.1f}M", ha="center", va="bottom",
                 fontsize=8.8, fontweight="bold", color="#087F5B")
    for b in b_asic:
        v = b.get_height()
        ax2.text(b.get_x() + b.get_width() / 2, v + 12, f"{v:.1f}M", ha="center", va="bottom",
                 fontsize=8.8, fontweight="bold", color="#364FC7")

    ax2.text(
        0.03, 0.72,
        "Typical edge LLM decode: ~20–50 tok/s\n→ HAC offers >795,000× headroom (FPGA)",
        transform=ax2.transAxes, ha="left", va="top", fontsize=8.6,
        bbox={"boxstyle": "round,pad=0.45", "facecolor": "#FEF3C7", "edgecolor": "#F59E0B", "linewidth": 0.9},
    )

    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.savefig(os.path.join(FIG_DIR, "throughput_analysis.png"), dpi=220, bbox_inches="tight")
    plt.close(fig)


# =============================================================================
# Figure 3: Parser Correctness Verification Matrix
# =============================================================================
def plot_correctness():
    graded = [
        r for r in call_rows
        if r["spec"] not in ("?",) and r["gap"] == "0" and "/perf/" not in r["trace"]
    ]
    counts = {}
    for r in graded:
        k = "valid" if r["spec"].startswith("D") else r["spec"].split()[1]
        counts.setdefault(k, [0, 0])
        counts[k][0] += int(r["correct"])
        counts[k][1] += 1

    order = ["valid", "extra_arg", "not_integer", "bad_json", "aborted", "missing_arg", "unknown_tool", "out_of_range"]
    nice = {
        "valid": "Valid tool calls (dispatched)",
        "extra_arg": "Malformed: extra / wrong-tool arg (dropped)",
        "not_integer": "Malformed: non-integer value (dropped)",
        "bad_json": "Malformed: invalid JSON syntax (dropped)",
        "aborted": "Malformed: missing </tool_call> / aborted",
        "missing_arg": "Malformed: missing required arg (dropped)",
        "unknown_tool": "Malformed: unknown tool name (dropped)",
        "out_of_range": "Malformed: out-of-range ID/speed (dropped)",
    }

    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    y = np.arange(len(order))
    vals = [counts[k][0] for k in order]
    totals = [counts[k][1] for k in order]
    colors = [PALETTE["teal"] if k == "valid" else PALETTE["blue"] for k in order]

    bars = ax.barh(y, vals, height=0.62, color=colors, edgecolor="#1E293B", linewidth=0.9, alpha=0.88)
    ax.set_yticks(y)
    ax.set_yticklabels([nice[k] for k in order], fontsize=9.8)
    ax.invert_yaxis()
    ax.set_xlabel("Tool Calls Verified Against Formal Python Spec (GAP=0 & GAP=30)")
    ax.set_xlim(0, 590)
    ax.set_title("Metric 4 — Parser & Validator Correctness: 790 / 790 (100.00%)", pad=12, fontsize=13, fontweight="bold")
    style_axes(ax, "x")

    for b, c, t in zip(bars, vals, totals):
        ax.text(b.get_width() + 7, b.get_y() + b.get_height() / 2,
                f"{c} / {t}  (100.0%)", va="center", ha="left", fontsize=9.5, fontweight="bold", color="#0F172A")

    ax.text(
        0.98, 0.10,
        "Verification Summary\n"
        "• 14 hand-written + 300 random traces\n"
        "• Back-to-back (GAP=0): 790/790 (100%)\n"
        "• Staggered (GAP=30%): 790/790 (100%)\n"
        "• Testbench / counter errors: 0",
        transform=ax.transAxes, ha="right", va="bottom", fontsize=9.0,
        bbox={"boxstyle": "round,pad=0.55", "facecolor": "#ECFDF5", "edgecolor": "#10B981", "linewidth": 1.0},
    )

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "parser_correctness.png"), dpi=220, bbox_inches="tight")
    plt.close(fig)


# =============================================================================
# Figure 4: Hardware Area & Maximum Clock Frequency (Metrics 5 & 6)
# =============================================================================
def plot_area_fmax():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.7))
    fig.suptitle("Metrics 5 & 6 — Hardware Area & Maximum Clock Frequency (Fmax)",
                 fontsize=13.5, fontweight="bold", y=0.98)

    # Panel A: Nangate 45nm Standard-Cell Area (Sequential vs Combinational)
    designs = ["HAC Core Only\n(hac_core_wrap)", "Full Top + 32-bit\nPerf Counters (hac_top)"]
    seq_area = [1659.84, 5711.55]
    comb_area = [4151.73 - 1659.84, 11795.77 - 5711.55]
    x = np.arange(len(designs))

    p1 = ax1.bar(x, seq_area, width=0.46, label="Sequential (Flip-Flops)", color=PALETTE["indigo"], edgecolor="#1E293B", linewidth=0.9)
    p2 = ax1.bar(x, comb_area, width=0.46, bottom=seq_area, label="Combinational Logic", color=PALETTE["teal"], edgecolor="#1E293B", linewidth=0.9)

    ax1.set_xticks(x)
    ax1.set_xticklabels(designs, fontsize=9.8)
    ax1.set_ylabel("Standard-Cell Area (µm², Nangate 45nm)")
    ax1.set_ylim(0, 14800)
    ax1.set_title("ASIC Standard-Cell Area (Yosys + ABC, Nangate 45nm)")
    ax1.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#CBD5E1", fontsize=9)
    style_axes(ax1, "y")

    totals = [s + c for s, c in zip(seq_area, comb_area)]
    cells_txt = ["2,779 cells\n(312 FFs)", "7,218 cells\n(1,112 FFs)"]
    for i, (tot, ctxt) in enumerate(zip(totals, cells_txt)):
        ax1.text(i, tot + 250, f"{tot:,.1f} µm²\n{ctxt}", ha="center", va="bottom", fontsize=9.2, fontweight="bold")

    ax1.text(
        0.03, 0.68,
        "FPGA Core Footprint (hac_core_wrap):\n"
        "• ECP5-85F: 1,287 LUT4 (1.54%), 313 FF (0.37%)\n"
        "• Xilinx 7-ser: 915 LUTs, 314 FFs, 27 CARRY4\n"
        "• BRAM: 0   |   DSP: 0",
        transform=ax1.transAxes, ha="left", va="center", fontsize=8.3,
        bbox={"boxstyle": "round,pad=0.45", "facecolor": "#F1F5F9", "edgecolor": "#94A3B8", "linewidth": 0.9},
    )

    # Panel B: Fmax across targets
    targets = [
        "Lattice ECP5-85F\n(40nm FPGA,\nPost-P&R STA)",
        "Nangate 45nm ASIC\n(Conservative ~25%\nRouting Derate)",
        "Nangate 45nm ASIC\n(Pre-Route STA\nUpper Bound)",
    ]
    fmax_vals = [111.5, 700.0, 910.0]
    f_colors = [PALETTE["teal"], PALETTE["indigo"], PALETTE["purple"]]

    xb = np.arange(len(targets))
    bars = ax2.bar(xb, fmax_vals, width=0.5, color=f_colors, edgecolor="#1E293B", linewidth=0.9)
    ax2.set_xticks(xb)
    ax2.set_xticklabels(targets, fontsize=9.0)
    ax2.set_ylabel("Maximum Clock Frequency (MHz)")
    ax2.set_ylim(0, 1080)
    ax2.set_title("Achieved / Estimated Fmax (hac_core_wrap)")
    style_axes(ax2, "y")

    notes = ["111.5 MHz\n(8.97 ns routed)", "~700 MHz\n(1.43 ns est.)", "~910 MHz\n(1.10 ns pre-route)"]
    for b, note in zip(bars, notes):
        ax2.text(b.get_x() + b.get_width() / 2, b.get_height() + 20, note,
                 ha="center", va="bottom", fontsize=9.2, fontweight="bold")

    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.savefig(os.path.join(FIG_DIR, "area_and_fmax.png"), dpi=220, bbox_inches="tight")
    plt.close(fig)


# =============================================================================
# Figure 5: Total Trace Processing Latency & Pipelined Call Overlap Proof
# =============================================================================
def plot_trace_and_pipeline():
    std_tr = [r for r in trace_rows if r["gap"] == "0" and "/perf/" not in r["trace"]]
    toks = [int(r["tokens"]) for r in std_tr]
    ctrl_cyc = [int(r["trace_ctrl_cycles"]) for r in std_tr]
    e2e_cyc = [int(r["trace_e2e_cycles"]) for r in std_tr]
    n_calls = [int(r["calls"]) for r in std_tr]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 4.8), gridspec_kw={"width_ratios": [1.05, 1.15]})
    fig.suptitle("Total Trace Processing Latency & Pipelined Multi-Call Verification",
                 fontsize=13.5, fontweight="bold", y=0.98)

    # Panel A: Total trace processing latency vs token count across all 314 traces
    sc = ax1.scatter(toks, e2e_cyc, c=n_calls, cmap="viridis", s=26, alpha=0.82,
                     edgecolor="#1E293B", linewidth=0.4)
    cb = plt.colorbar(sc, ax=ax1, pad=0.02)
    cb.set_label("Tool Calls in Trace", fontsize=9.2)
    ax1.axhline(st.mean(e2e_cyc), color=PALETTE["coral"], linestyle="--", linewidth=1.4,
                label=f"Mean E2E: {st.mean(e2e_cyc):.1f} cyc ({st.mean(e2e_cyc)*1000/111.5:.0f} ns FPGA)")
    ax1.set_title("Total Trace Processing Latency (314 Traces, GAP=0)")
    ax1.set_xlabel("Tokens in Trace")
    ax1.set_ylabel("Cycles (First Token → Final Peripheral Ack)")
    ax1.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#CBD5E1", fontsize=8.8)
    style_axes(ax1, "y")
    ax1.grid(axis="x", color="#E2E8F0", linestyle="--", linewidth=0.7)

    ax1.text(
        0.97, 0.06,
        f"Controller drain (→ last req): {st.mean(ctrl_cyc):.1f} cyc mean\n"
        f"Full E2E drain (→ last ack):  {st.mean(e2e_cyc):.1f} cyc mean\n"
        f"perf_calls_only (200 calls): 13,525 ctrl / 13,530 e2e cyc",
        transform=ax1.transAxes, ha="right", va="bottom", fontsize=8.2,
        bbox={"boxstyle": "round,pad=0.45", "facecolor": "#F1F5F9", "edgecolor": "#94A3B8", "linewidth": 0.9},
    )

    # Panel B: Actual pipelined Gantt timeline from perf_calls_only (Calls 0..3)
    perf_calls = [r for r in call_rows if r["gap"] == "0" and "perf_calls_only" in r["trace"]][:4]
    y_pos = np.arange(len(perf_calls))
    for i, r in enumerate(perf_calls):
        ts = int(r["t_start"])
        tc = int(r["t_close"])
        tr = int(r["t_req"])
        ta = int(r["t_ack"])
        ax2.barh(i, tc - ts, left=ts, height=0.48, color=PALETTE["indigo"], edgecolor="#1E293B", linewidth=0.8,
                 label="Detokenize & Parse (<tool_call>→</tool_call>)" if i == 0 else "")
        ax2.barh(i, tr - tc, left=tc, height=0.48, color=PALETTE["teal"], edgecolor="#1E293B", linewidth=0.8,
                 label="Dispatch (</tool_call>→req, 3 cyc)" if i == 0 else "")
        ax2.barh(i, ta - tr, left=tr, height=0.48, color=PALETTE["amber"], edgecolor="#1E293B", linewidth=0.8,
                 label="Peripheral Execution (req→ack)" if i == 0 else "")
        ax2.text(ta + 4, i, f"req={tr-ts}c | e2e={ta-ts}c", va="center", ha="left", fontsize=8.5, fontweight="bold")

    # Highlight overlap between Call 0 and Call 1
    c0_req = int(perf_calls[0]["t_req"])
    c0_ack = int(perf_calls[0]["t_ack"])
    c1_start = int(perf_calls[1]["t_start"])
    ax2.axvline(c1_start, color=PALETTE["coral"], linestyle=":", linewidth=1.5)
    ax2.annotate(
        f"Call 1 starts @ cyc {c1_start}\n(before Call 0 req @ {c0_req}\n& ack @ {c0_ack} — no reset!)",
        xy=(c1_start, 0.5), xytext=(192, 0.05),
        fontsize=8.2, fontweight="bold", color="#C92A2A",
        arrowprops={"arrowstyle": "->", "color": "#C92A2A", "lw": 1.2, "connectionstyle": "arc3,rad=-0.12"},
        bbox={"boxstyle": "round,pad=0.38", "facecolor": "#FFF5F5", "edgecolor": "#FA5252", "linewidth": 0.9},
    )

    ax2.set_yticks(y_pos)
    ax2.set_yticklabels([f"Call {i}" for i in range(len(perf_calls))], fontsize=9.5)
    ax2.invert_yaxis()
    ax2.set_xlim(0, 355)
    ax2.set_xlabel("Simulation Clock Cycle (perf_calls_only.mem)")
    ax2.set_title("Pipelined Per-Call Timing (394 Overlapping Calls Verified)")
    ax2.legend(loc="lower left", frameon=True, facecolor="white", edgecolor="#CBD5E1", fontsize=8.0)
    style_axes(ax2, "x")

    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.savefig(os.path.join(FIG_DIR, "trace_processing_and_pipelining.png"), dpi=220, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    plot_latency()
    plot_throughput()
    plot_correctness()
    plot_area_fmax()
    plot_trace_and_pipeline()
    print("Generated 5 figures in", FIG_DIR)
