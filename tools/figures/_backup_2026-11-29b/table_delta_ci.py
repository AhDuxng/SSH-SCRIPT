# Bảng phụ lục tab:delta_ci: ΔM và CI 95 % cho W1–W4 trên ba đường (delta_ci.py) và Remote AI Agent
# (delta_ci_agent.py). Ghi figures/heatmap/table_delta_ci.tex; nội dung được chép vào 6_appendix.tex.

from __future__ import annotations

import csv

import data

HEAT = data.REPO / "figures" / "heatmap"
ROWS = ["W1-S1", "W1-S2", "W1-S4", "W2-S1", "W2-S2", "W2-S4",
        "W3-I1", "W3-I2", "W3-I4", "W4-CMD", "W4-OUTPUT", "W4-MIX"]
COLS = [("pi-pi", "low"), ("pi-pi", "medium"), ("pi-pi", "high"),
        ("pi-pc-lan", "low"), ("pi-pc-lan", "medium"), ("pi-pc-lan", "high"),
        ("pi-aws", "real"), ("agent", "low"), ("agent", "medium"), ("agent", "high")]

HEAD = r"""\begin{table*}[t]
    \centering
    \caption{\textbf{Relative change $\Delta M$ (\%) of SSH3 with respect to SSH and its 95\% confidence interval (CI).} The values of $\Delta M$ are those of Fig.~\ref{fig:delta_overview}. In Remote AI Agent, $\Delta M$ uses the tool-call time. Each interval comes from 2000 bootstrap replicates over the five blocks of a configuration in W1 to W4 and over the ten blocks in Remote AI Agent. Negative values show that SSH3 is faster. Loss rates are per direction.}
    \label{tab:delta_ci}
    \tablefloatfalse
    \scriptsize
    \setlength{\tabcolsep}{2pt}
    \resizebox{\textwidth}{!}{%
    \begin{tabular}{@{}ll*{3}{r}@{\hspace{8pt}}*{3}{r}@{\hspace{8pt}}r@{\hspace{8pt}}*{3}{r}@{}}
    \toprule
     & & \multicolumn{3}{c}{\textbf{Main emulated path}} & \multicolumn{3}{c}{\textbf{Second emulated path}} & \textbf{Real network path} & \multicolumn{3}{c}{\textbf{Remote AI Agent}} \\
    \cmidrule(lr){3-5}\cmidrule(lr){6-8}\cmidrule(lr){9-9}\cmidrule(lr){10-12}
    \textbf{Scenario} & & \textbf{0\%} & \textbf{1.5\%} & \textbf{3\%} & \textbf{0\%} & \textbf{1.5\%} & \textbf{3\%} & \textbf{No emulation} & \textbf{0\%} & \textbf{1.5\%} & \textbf{3\%} \\
    \midrule
"""
TAIL = r"""    \bottomrule
    \end{tabular}}
\end{table*}
"""


def num(x: str, sign: bool) -> str:
    v = float(x)
    return ("$-$" if v < 0 else ("$+$" if sign else "")) + f"{abs(v):.2f}"


def main() -> int:
    cells = {}
    for r in csv.DictReader(open(HEAT / "ssh3_vs_ssh_mean_testbeds_delta_ci.csv")):
        assert r["blocks"] == "5"
        cells[(r["scenario"], r["testbed"], r["condition"])] = r
    for r in csv.DictReader(open(HEAT / "agent_tool_call_delta_ci.csv")):
        assert r["blocks"] == "10"
        cells[(r["scenario"], "agent", r["profile"])] = r
    lines, zero = [], {"paths": 0, "agent": 0}
    for k, sc in enumerate(ROWS):
        vals = [cells[(sc, tb, c)] for tb, c in COLS]
        for (tb, _), v in zip(COLS, vals):
            if float(v["ci_low"]) <= 0 <= float(v["ci_high"]):
                zero["agent" if tb == "agent" else "paths"] += 1
        a, b = ("W4-Multi-", "Workload") if sc == "W4-MIX" else (sc, "")
        if k:
            lines.append("    \\midrule")
        lines.append(f"    {a} & $\\Delta M$ & " + " & ".join(num(v["change_pct"], True) for v in vals) + " \\\\")
        lines.append(f"    {b} & CI & " + " & ".join(
            f"[{num(v['ci_low'], False)},\\,{num(v['ci_high'], False)}]" for v in vals) + " \\\\")
    out = HEAT / "table_delta_ci.tex"
    out.write_text(HEAD + "\n".join(lines) + "\n" + TAIL)
    print(out, "intervals including zero:", zero)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
