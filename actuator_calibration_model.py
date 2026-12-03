"""
Actuator (Water Pump) Calibration & Linear Regression Model
---------------------------------------------------------
Reads `Actuator Caliberation.xlsx`, normalizes stopwatch time entries
(`h:mm` serial `0:16` in A2 and `M.SS` entries `0.25`..`3.33` in A3:A21)
into elapsed seconds, fits Ordinary Least Squares (OLS) linear regression
models, and exports coefficients + diagnostic plots.
"""

from __future__ import annotations

import json
import math
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_XLSX_PATH = BASE_DIR / "Actuator Caliberation.xlsx"
DEFAULT_JSON_PATH = BASE_DIR / "Reports" / "actuator_calibration_model.json"
DEFAULT_PLOT_PATH = BASE_DIR / "Reports" / "actuator_calibration_regression.png"

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
TIME_NUM_FMT_IDS = {18, 19, 20, 21, 45, 46, 47}  # Built-in Excel time formats


@dataclass
class CalibrationPoint:
    row_index: int
    raw_label: str
    time_seconds: float
    water_ml: float


@dataclass
class LinearRegressionResult:
    name: str
    x_label: str
    y_label: str
    n: int
    slope: float
    intercept: float
    r_squared: float
    adj_r_squared: float
    rmse: float
    mae: float
    se_slope: float
    se_intercept: float
    predictions: List[float]
    residuals: List[float]


def _parse_excel_time_cell(raw_val: str, is_time_fmt: bool) -> Tuple[str, float]:
    """Convert raw Excel numeric/time cell into (display_label, total_seconds)."""
    num = float(raw_val)

    # Excel stores `0:16` (typed with a colon) as fraction of a 24h day with numFmtId=20 (h:mm).
    if is_time_fmt:
        total_minutes = round(num * 24.0 * 60.0)
        return f"0:{total_minutes:02d}", float(total_minutes)

    # Remaining cells were entered as `M.SS` (e.g., 1.06 = 1 min 06 sec, 2.01 = 2 min 01 sec).
    # Format to 2 decimal places so trailing zeros like `1.10` aren't lost.
    formatted = f"{num:.2f}"
    mins_str, secs_str = formatted.split(".")
    minutes = int(mins_str)
    seconds = int(secs_str)
    if seconds >= 60:
        raise ValueError(f"Invalid M.SS stopwatch value '{raw_val}' (seconds >= 60)")
    return formatted, float(minutes * 60 + seconds)


def load_calibration_data(xlsx_path: Path = DEFAULT_XLSX_PATH) -> List[CalibrationPoint]:
    """Parse calibration measurements directly from the .xlsx worksheet XML."""
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{{{MAIN_NS}}}si"):
                text = "".join(t.text or "" for t in si.iter(f"{{{MAIN_NS}}}t"))
                shared_strings.append(text)

        # Map cellXfs index -> numFmtId so we detect Excel time-formatted cells (e.g. A2).
        style_num_fmts: Dict[int, int] = {}
        if "xl/styles.xml" in zf.namelist():
            st_root = ET.fromstring(zf.read("xl/styles.xml"))
            cell_xfs = st_root.find(f"{{{MAIN_NS}}}cellXfs")
            if cell_xfs is not None:
                for idx, xf in enumerate(cell_xfs.findall(f"{{{MAIN_NS}}}xf")):
                    style_num_fmts[idx] = int(xf.attrib.get("numFmtId", "0"))

        sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        points: List[CalibrationPoint] = []

        for row in sheet_root.iter(f"{{{MAIN_NS}}}row"):
            row_idx = int(row.attrib.get("r", "0"))
            if row_idx <= 1:
                continue  # Header row

            cells: Dict[str, Tuple[str | None, int]] = {}
            for cell in row.findall(f"{{{MAIN_NS}}}c"):
                ref = cell.attrib.get("r", "")
                col = "".join(ch for ch in ref if ch.isalpha())
                cell_type = cell.attrib.get("t", "")
                style_idx = int(cell.attrib.get("s", "0"))
                v_el = cell.find(f"{{{MAIN_NS}}}v")
                val = v_el.text if v_el is not None else None
                if cell_type == "s" and val is not None:
                    val = shared_strings[int(val)]
                cells[col] = (val, style_num_fmts.get(style_idx, 0))

            if "A" not in cells or "B" not in cells:
                continue
            raw_a, num_fmt_a = cells["A"]
            raw_b, _ = cells["B"]
            if raw_a is None or raw_b is None:
                continue

            raw_label, time_sec = _parse_excel_time_cell(
                raw_a, is_time_fmt=(num_fmt_a in TIME_NUM_FMT_IDS)
            )
            points.append(
                CalibrationPoint(
                    row_index=row_idx,
                    raw_label=raw_label,
                    time_seconds=time_sec,
                    water_ml=float(raw_b),
                )
            )

    return points


def fit_ols(
    x: List[float],
    y: List[float],
    name: str,
    x_label: str,
    y_label: str,
) -> LinearRegressionResult:
    """Fit Ordinary Least Squares regression y = slope * x + intercept."""
    n = len(x)
    if n < 3 or n != len(y):
        raise ValueError("Need at least 3 paired data points for OLS regression.")

    mean_x = sum(x) / n
    mean_y = sum(y) / n
    sxx = sum((xi - mean_x) ** 2 for xi in x)
    sxy = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(x, y))
    syy = sum((yi - mean_y) ** 2 for yi in y)

    slope = sxy / sxx
    intercept = mean_y - slope * mean_x

    predictions = [slope * xi + intercept for xi in x]
    residuals = [yi - pi for yi, pi in zip(y, predictions)]
    sse = sum(r ** 2 for r in residuals)

    r_squared = 1.0 - (sse / syy)
    adj_r_squared = 1.0 - (1.0 - r_squared) * (n - 1) / (n - 2)
    rmse = math.sqrt(sse / n)
    mae = sum(abs(r) for r in residuals) / n

    s2 = sse / (n - 2)
    se_slope = math.sqrt(s2 / sxx)
    se_intercept = math.sqrt(s2 * (1.0 / n + (mean_x ** 2) / sxx))

    return LinearRegressionResult(
        name=name,
        x_label=x_label,
        y_label=y_label,
        n=n,
        slope=slope,
        intercept=intercept,
        r_squared=r_squared,
        adj_r_squared=adj_r_squared,
        rmse=rmse,
        mae=mae,
        se_slope=se_slope,
        se_intercept=se_intercept,
        predictions=predictions,
        residuals=residuals,
    )


def fit_zero_intercept(x: List[float], y: List[float]) -> Dict[str, float]:
    """Fit proportional model y = k * x constrained through the origin."""
    n = len(x)
    slope = sum(xi * yi for xi, yi in zip(x, y)) / sum(xi ** 2 for xi in x)
    mean_y = sum(y) / n
    sse = sum((yi - slope * xi) ** 2 for xi, yi in zip(x, y))
    syy = sum((yi - mean_y) ** 2 for yi in y)
    return {
        "slope": slope,
        "r_squared": 1.0 - sse / syy,
        "rmse": math.sqrt(sse / n),
    }


# Pre-fitted default coefficients from `Actuator Caliberation.xlsx` (updated on import or run)
FORWARD_SLOPE_ML_PER_SEC = 9.778709
FORWARD_INTERCEPT_ML = -27.124803
INVERSE_SLOPE_SEC_PER_ML = 0.102038
INVERSE_INTERCEPT_SEC = 3.010526


def predict_water_ml(
    runtime_seconds: float,
    slope: float = FORWARD_SLOPE_ML_PER_SEC,
    intercept: float = FORWARD_INTERCEPT_ML,
) -> float:
    """Predict dispensed water volume (mL) for a given pump runtime (s)."""
    if runtime_seconds <= 0.0:
        return 0.0
    return max(0.0, slope * runtime_seconds + intercept)


def predict_runtime_seconds(
    target_water_ml: float,
    slope: float = INVERSE_SLOPE_SEC_PER_ML,
    intercept: float = INVERSE_INTERCEPT_SEC,
) -> float:
    """Predict required pump runtime (s) to dispense `target_water_ml` (mL)."""
    if target_water_ml <= 0.0:
        return 0.0
    return max(0.0, slope * target_water_ml + intercept)


def export_model_json(
    points: List[CalibrationPoint],
    forward: LinearRegressionResult,
    inverse: LinearRegressionResult,
    zero_origin: Dict[str, float],
    output_path: Path = DEFAULT_JSON_PATH,
) -> Path:
    """Save fitted calibration parameters and dataset to JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source_file": DEFAULT_XLSX_PATH.name,
        "time_parsing_note": "Cell A2 stored as Excel h:mm (0:16 -> 16s); A3:A21 stored as M.SS (0.25..3.33 -> 25..213s).",
        "sample_count": len(points),
        "forward_model_volume_from_time": {
            "equation": f"water_ml = {forward.slope:.6f} * time_sec + ({forward.intercept:.6f})",
            "slope_ml_per_sec": round(forward.slope, 6),
            "intercept_ml": round(forward.intercept, 6),
            "r_squared": round(forward.r_squared, 6),
            "adj_r_squared": round(forward.adj_r_squared, 6),
            "rmse_ml": round(forward.rmse, 4),
            "mae_ml": round(forward.mae, 4),
            "se_slope": round(forward.se_slope, 6),
            "se_intercept": round(forward.se_intercept, 4),
        },
        "inverse_model_time_from_volume": {
            "equation": f"time_sec = {inverse.slope:.6f} * water_ml + {inverse.intercept:.6f}",
            "slope_sec_per_ml": round(inverse.slope, 6),
            "intercept_sec": round(inverse.intercept, 6),
            "r_squared": round(inverse.r_squared, 6),
            "adj_r_squared": round(inverse.adj_r_squared, 6),
            "rmse_sec": round(inverse.rmse, 4),
            "mae_sec": round(inverse.mae, 4),
            "se_slope": round(inverse.se_slope, 6),
            "se_intercept": round(inverse.se_intercept, 4),
        },
        "zero_intercept_reference": {
            "equation": f"water_ml = {zero_origin['slope']:.6f} * time_sec",
            "flow_rate_ml_per_sec": round(zero_origin["slope"], 6),
            "r_squared": round(zero_origin["r_squared"], 6),
            "rmse_ml": round(zero_origin["rmse"], 4),
        },
        "data": [
            {
                "row": p.row_index,
                "raw_time": p.raw_label,
                "time_seconds": p.time_seconds,
                "water_ml": p.water_ml,
                "predicted_water_ml": round(pred, 2),
                "residual_ml": round(res, 2),
            }
            for p, pred, res in zip(points, forward.predictions, forward.residuals)
        ],
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_path


def generate_plot(
    points: List[CalibrationPoint],
    forward: LinearRegressionResult,
    zero_origin: Dict[str, float],
    output_path: Path = DEFAULT_PLOT_PATH,
) -> Path | None:
    """Generate regression fit + residual diagnostic plot using matplotlib."""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    times = [p.time_seconds for p in points]
    volumes = [p.water_ml for p in points]

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(9, 7.5), gridspec_kw={"height_ratios": [2.2, 1.0]}, sharex=True
    )
    fig.patch.set_facecolor("#ffffff")

    # Top panel: Data + OLS fit + Zero-intercept fit
    ax1.scatter(times, volumes, color="#1d4ed8", s=55, zorder=4, label="Measured Data (n = 20)")
    line_x = [0.0, max(times) + 10.0]
    line_y = [forward.slope * x + forward.intercept for x in line_x]
    zero_y = [zero_origin["slope"] * x for x in line_x]

    ax1.plot(
        line_x,
        line_y,
        color="#dc2626",
        linewidth=2.2,
        label=(
            f"OLS Fit: V = {forward.slope:.4f}·t - {abs(forward.intercept):.2f} mL "
            f"(R² = {forward.r_squared:.4f}, RMSE = {forward.rmse:.2f} mL)"
        ),
    )
    ax1.plot(
        line_x,
        zero_y,
        color="#059669",
        linestyle="--",
        linewidth=1.5,
        label=f"Origin Fit: V = {zero_origin['slope']:.4f}·t (R² = {zero_origin['r_squared']:.4f})",
    )
    ax1.set_ylabel("Water Output (mL)", fontsize=11, fontweight="bold")
    ax1.set_title("Actuator (Water Pump) Linear Regression Calibration", fontsize=13, fontweight="bold", pad=12)
    ax1.grid(True, linestyle=":", alpha=0.6)
    ax1.legend(loc="upper left", frameon=True, fontsize=9.5)

    # Bottom panel: Residuals
    ax2.axhline(0.0, color="#374151", linewidth=1.2, linestyle="-")
    ax2.stem(times, forward.residuals, linefmt="#6366f1", markerfmt="o", basefmt=" ")
    ax2.set_xlabel("Pump Runtime (seconds)", fontsize=11, fontweight="bold")
    ax2.set_ylabel("Residual (mL)", fontsize=11, fontweight="bold")
    ax2.set_title("OLS Residuals (Measured − Predicted)", fontsize=10.5)
    ax2.grid(True, linestyle=":", alpha=0.6)

    plt.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)
    return output_path


def main() -> None:
    points = load_calibration_data()
    times = [p.time_seconds for p in points]
    volumes = [p.water_ml for p in points]

    forward = fit_ols(times, volumes, "Volume ~ Time", "Time (s)", "Water Out (mL)")
    inverse = fit_ols(volumes, times, "Time ~ Volume", "Water Out (mL)", "Time (s)")
    zero_origin = fit_zero_intercept(times, volumes)

    json_path = export_model_json(points, forward, inverse, zero_origin)
    plot_path = generate_plot(points, forward, zero_origin)

    print("=== Actuator Calibration Linear Regression ===")
    print(f"Source: {DEFAULT_XLSX_PATH.name} ({len(points)} samples)")
    print(
        f"\n[1] Forward Model (Predict Water Output from Runtime):\n"
        f"    Water_mL = {forward.slope:.6f} * Time_s + ({forward.intercept:.6f})\n"
        f"    R^2 = {forward.r_squared:.6f} | Adj R^2 = {forward.adj_r_squared:.6f} | "
        f"RMSE = {forward.rmse:.3f} mL | MAE = {forward.mae:.3f} mL"
    )
    print(
        f"\n[2] Inverse Control Model (Compute Pump Runtime for Target Volume):\n"
        f"    Time_s = {inverse.slope:.6f} * Target_mL + {inverse.intercept:.6f}\n"
        f"    R^2 = {inverse.r_squared:.6f} | Adj R^2 = {inverse.adj_r_squared:.6f} | "
        f"RMSE = {inverse.rmse:.3f} s | MAE = {inverse.mae:.3f} s"
    )
    print(
        f"\n[3] Zero-Intercept Reference:\n"
        f"    Water_mL = {zero_origin['slope']:.6f} * Time_s "
        f"(R^2 = {zero_origin['r_squared']:.6f}, RMSE = {zero_origin['rmse']:.3f} mL)"
    )
    print("\n--- Calibration Table ---")
    print(f"{'Row':>3} | {'Raw':>6} | {'Time(s)':>7} | {'Actual(mL)':>10} | {'Pred(mL)':>9} | {'Resid(mL)':>9}")
    for p, pred, res in zip(points, forward.predictions, forward.residuals):
        print(f"{p.row_index:>3} | {p.raw_label:>6} | {p.time_seconds:>7.0f} | {p.water_ml:>10.1f} | {pred:>9.2f} | {res:>+9.2f}")

    print(f"\nSaved JSON model: {json_path}")
    if plot_path:
        print(f"Saved regression plot: {plot_path}")


if __name__ == "__main__":
    main()
