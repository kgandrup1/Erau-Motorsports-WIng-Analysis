import os
import sys
import re
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

# ---------- Config ----------
FILE_PATH = os.path.expanduser("~/Downloads/WingTestERXResults.xlsx")
SHEET_NAME = "Sheet1"
ADJUSTED_NOTE = "Multiply all values by 2 (except CoP)"
# ---------------------------

def fail(msg: str):
    print(f"[ERROR] {msg}", file=sys.stderr)
    sys.exit(1)

if not os.path.exists(FILE_PATH):
    fail(f"File not found: {FILE_PATH}")

try:
    raw = pd.read_excel(FILE_PATH, sheet_name=SHEET_NAME, header=None)
except Exception as e:
    fail(f"Failed reading Excel sheet '{SHEET_NAME}': {e}")

# 1) Find the "adjusted" note row
note_row_idx = None
for i in range(len(raw)):
    row = raw.iloc[i].astype(str).fillna("")
    if any(ADJUSTED_NOTE in cell for cell in row):
        note_row_idx = i
        break

if note_row_idx is None:
    fail(f"Could not find the adjusted note: '{ADJUSTED_NOTE}' in {SHEET_NAME}")

# 2) Find the header row below the note (looking for 'Run ID', 'Area (m^2)', 'Cl', 'Cd')
header_row_idx = None
for i in range(note_row_idx, min(note_row_idx + 20, len(raw))):
    row = raw.iloc[i].astype(str).fillna("")
    if ("Run ID" in row.values) and ("Area (m^2)" in row.values) and ("Cl" in row.values) and ("Cd" in row.values):
        header_row_idx = i
        break

if header_row_idx is None:
    fail("Could not find the adjusted table header row with columns like 'Run ID', 'Area (m^2)', 'Cl', 'Cd'.")

# 3) Build column index map from the header row
header_vals = raw.iloc[header_row_idx].astype(str).fillna("")
colmap = {}
for j, name in enumerate(header_vals):
    if name.strip():
        colmap[name.strip()] = j

# Required columns (Run ID + at least Cl & Cd)
required = ["Run ID", "Cl", "Cd"]
for req in required:
    if req not in colmap:
        fail(f"Required column '{req}' not found in adjusted header.")

# Optional columns
opt_cols = ["Area (m^2)", "Cs", "CoP X", "CoP Y", "CoP Z"]
present_opts = [c for c in opt_cols if c in colmap]

# 4) Extract table rows until we hit an empty/invalid run id
start = header_row_idx + 1
data_rows = []
rake_re = re.compile(r"^\s*-?\d+\s*\|\s*-?\d+\s*$")
for i in range(start, len(raw)):
    rid = raw.iat[i, colmap["Run ID"]]
    if pd.isna(rid):
        break
    rid_str = str(rid).strip()
    if not rake_re.match(rid_str):
        # stop when the table ends
        break
    row_dict = {
        "Run ID": rid_str,
        "Cl": pd.to_numeric(raw.iat[i, colmap["Cl"]], errors="coerce"),
        "Cd": pd.to_numeric(raw.iat[i, colmap["Cd"]], errors="coerce"),
    }
    for c in present_opts:
        row_dict[c] = pd.to_numeric(raw.iat[i, colmap[c]], errors="coerce") if c != "Area (m^2)" else pd.to_numeric(raw.iat[i, colmap[c]], errors="coerce")
    data_rows.append(row_dict)

if not data_rows:
    fail("Adjusted table appears empty or could not be parsed.")

df = pd.DataFrame(data_rows)

# 5) The adjusted section is already scaled (per the note). Do NOT multiply again.

# 6) Parse Pitch | Yaw from Run ID
parts = df["Run ID"].str.split("|", n=1, expand=True)
df["Pitch"] = parts[0].str.strip().astype(int)
df["Yaw"]   = parts[1].str.strip().astype(int)

# 7) Efficiency metric
df["Cl_over_Cd"] = df["Cl"] / df["Cd"]

# 8) Baseline at 0|0
baseline = df[(df["Pitch"] == 0) & (df["Yaw"] == 0)]
if baseline.empty:
    fail("Baseline (Run ID '0|0') not found in the adjusted section.")
baseline_Cl  = baseline["Cl"].mean(skipna=True)
baseline_Cd  = baseline["Cd"].mean(skipna=True)
baseline_eff = baseline["Cl_over_Cd"].mean(skipna=True)

# 9) Deltas vs baseline
df["dCl_vs_0_0"]  = df["Cl"] - baseline_Cl
df["dCd_vs_0_0"]  = df["Cd"] - baseline_Cd
df["dEff_vs_0_0"] = df["Cl_over_Cd"] - baseline_eff

# 10) Aggregate by Pitch (average across Yaw) for clean trends
group = (df
         .groupby("Pitch", as_index=False)
         .agg({
             "Cl": "mean",
             "Cd": "mean",
             "Cl_over_Cd": "mean",
             "dCl_vs_0_0": "mean",
             "dCd_vs_0_0": "mean",
             "dEff_vs_0_0": "mean",
             "Yaw": "nunique"
         })
         .rename(columns={"Yaw": "NumYawSamples"})
         .sort_values("Pitch"))

# 11) Print summary table
cols = ["Pitch","Cl","Cd","Cl_over_Cd","dCl_vs_0_0","dCd_vs_0_0","dEff_vs_0_0","NumYawSamples"]
cols = [c for c in cols if c in group.columns]
print("\n=== Adjusted Data — Aggregated by Pitch (mean across Yaw) ===")
print(group[cols].to_string(index=False))

# 12) Extremes (efficiency vs baseline)
best = group.iloc[group["dEff_vs_0_0"].idxmax()]
worst = group.iloc[group["dEff_vs_0_0"].idxmin()]
print(f"\nBest Pitch vs baseline (Cl/Cd): {int(best['Pitch'])}  ΔEff={best['dEff_vs_0_0']:.4f}")
print(f"Worst Pitch vs baseline (Cl/Cd): {int(worst['Pitch'])}  ΔEff={worst['dEff_vs_0_0']:.4f}")

# 13) Plots
def line_plot(x, y, title, xlab="Pitch", ylab="Value"):
    if y not in group.columns or group[y].dropna().empty:
        return
    plt.figure(figsize=(8,6))
    plt.plot(group[x], group[y], marker="o")
    plt.xlabel(xlab)
    plt.ylabel(ylab)
    plt.title(title)
    if y.startswith("d"):
        plt.axhline(0.0, linestyle="--")
    plt.tight_layout()
    plt.show()

line_plot("Pitch", "Cl", "Adjusted: Cl vs Pitch (mean across Yaw)", ylab="Cl")
line_plot("Pitch", "Cd", "Adjusted: Cd vs Pitch (mean across Yaw)", ylab="Cd")
line_plot("Pitch", "dEff_vs_0_0", "Adjusted: Δ(Cl/Cd) vs Pitch (relative to 0|0)", ylab="Δ(Cl/Cd)")