import os
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")  # Non-interactive backend for Flask
import matplotlib.pyplot as plt
import plotly.express as px


class PipelineError(Exception):
    """Custom exception for graceful error handling in the Flask dashboard."""
    pass


# ==============================================================================
# STAGE 1 & 2: LOAD AND STANDARDIZE NASA POWER CSV FILES
# ==============================================================================
def load_nasa_power_csv(filepath: str, zone_name: str, latitude: float, elevation_m: float) -> pd.DataFrame:
    """
    Loads a NASA POWER CSV file by dynamically finding where '-END HEADER-' ends,
    standardizes date columns, and attaches agroclimatic zone metadata.
    """
    if not os.path.exists(filepath):
        raise PipelineError(f"Dataset file not found: {filepath}")

    header_end_idx = None
    with open(filepath, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f):
            if "-END HEADER-" in line:
                header_end_idx = idx
                break

    if header_end_idx is None:
        raise PipelineError(f"Invalid NASA POWER file format (missing -END HEADER-) in {filepath}")

    df = pd.read_csv(filepath, skiprows=header_end_idx + 1)
    df.columns = [col.strip().upper() for col in df.columns]

    required_cols = {"YEAR", "DOY", "T2M_MAX", "T2M_MIN", "RH2M", "ALLSKY_SFC_SW_DWN", "WS2M"}
    missing = required_cols - set(df.columns)
    if missing:
        raise PipelineError(f"Missing required NASA POWER columns {missing} in {filepath}")

    # Build YYYY-MM-DD date from YEAR and DOY (Day of Year)
    df["DATE"] = pd.to_datetime(
        df["YEAR"].astype(str) + df["DOY"].astype(str).str.zfill(3),
        format="%Y%j",
        errors="coerce"
    )
    df["MONTH"] = df["DATE"].dt.month
    df["YEAR_MONTH"] = df["DATE"].dt.to_period("M").astype(str)

    # Philippine PAGASA Climate Classification: Dry (Nov-Apr) vs Wet (May-Oct)
    df["SEASON"] = np.where(df["MONTH"].isin([11, 12, 1, 2, 3, 4]), "Dry Season (Nov-Apr)", "Wet Season (May-Oct)")
    df["ZONE"] = zone_name
    df["LATITUDE"] = latitude
    df["ELEVATION_M"] = elevation_m

    return df


# ==============================================================================
# STAGE 3 & 4: FILTER AND CLEAN DATA
# ==============================================================================
def clean_weather_data(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """
    Replaces NASA POWER missing flags (-999), removes invalid dates/duplicates,
    enforces physical bounds, and returns cleaned data + cleaning summary.
    """
    raw_rows = len(df)
    numeric_cols = ["T2M_MAX", "T2M_MIN", "RH2M", "ALLSKY_SFC_SW_DWN", "WS2M"]

    # Replace NASA POWER sentinel missing value (-999) with NaN
    df[numeric_cols] = df[numeric_cols].replace(-999.0, np.nan)
    missing_values_count = int(df[numeric_cols].isna().sum().sum())

    # Drop rows with missing sensor values or invalid dates
    df_clean = df.dropna(subset=["DATE"] + numeric_cols).copy()
    dropped_missing = raw_rows - len(df_clean)

    # Remove duplicate (ZONE, DATE) observations
    before_dedup = len(df_clean)
    df_clean = df_clean.drop_duplicates(subset=["ZONE", "DATE"]).copy()
    duplicates_removed = before_dedup - len(df_clean)

    # Filter physically impossible values (e.g., negative solar radiation or Tmax < Tmin)
    valid_mask = (
        (df_clean["ALLSKY_SFC_SW_DWN"] >= 0) &
        (df_clean["RH2M"].between(0, 100)) &
        (df_clean["WS2M"] >= 0) &
        (df_clean["T2M_MAX"] >= df_clean["T2M_MIN"])
    )
    excluded_invalid = int((~valid_mask).sum())
    df_clean = df_clean[valid_mask].sort_values(["ZONE", "DATE"]).reset_index(drop=True)

    cleaning_summary = {
        "raw_rows": raw_rows,
        "missing_cells_detected": missing_values_count,
        "rows_dropped_missing": dropped_missing,
        "duplicates_removed": duplicates_removed,
        "rows_excluded_physical_bounds": excluded_invalid,
        "final_clean_rows": len(df_clean),
    }
    return df_clean, cleaning_summary


# ==============================================================================
# ENGINEERING MODEL: FAO-56 PENMAN-MONTEITH REFERENCE EVAPOTRANSPIRATION (ET0)
# ==============================================================================
def compute_fao56_et0(df: pd.DataFrame) -> pd.DataFrame:
    """
    Computes daily Reference Evapotranspiration ET0 (mm/day) using the standardized
    FAO-56 Penman-Monteith equation (Allen et al., 1998) for a short grass reference crop.
    """
    data = df.copy()
    tmax = data["T2M_MAX"].to_numpy(dtype=float)
    tmin = data["T2M_MIN"].to_numpy(dtype=float)
    rh_mean = data["RH2M"].to_numpy(dtype=float)
    rs = data["ALLSKY_SFC_SW_DWN"].to_numpy(dtype=float)  # MJ/m^2/day
    u2 = data["WS2M"].to_numpy(dtype=float)               # m/s
    doy = data["DOY"].to_numpy(dtype=float)
    lat_deg = data["LATITUDE"].to_numpy(dtype=float)
    z = data["ELEVATION_M"].to_numpy(dtype=float)

    tmean = (tmax + tmin) / 2.0

    # Atmospheric pressure P (kPa) and psychrometric constant gamma (kPa/°C)
    P = 101.3 * (((293.0 - 0.0065 * z) / 293.0) ** 5.26)
    gamma = 0.000665 * P

    # Slope of saturation vapor pressure curve Delta (kPa/°C)
    delta = (4098.0 * (0.6108 * np.exp((17.27 * tmean) / (tmean + 237.3)))) / ((tmean + 237.3) ** 2)

    # Mean saturation vapor pressure es (kPa) and actual vapor pressure ea (kPa)
    e_tmax = 0.6108 * np.exp((17.27 * tmax) / (tmax + 237.3))
    e_tmin = 0.6108 * np.exp((17.27 * tmin) / (tmin + 237.3))
    es = (e_tmax + e_tmin) / 2.0
    ea = (rh_mean / 100.0) * es

    # Extraterrestrial radiation Ra (MJ/m^2/day)
    phi = np.deg2rad(lat_deg)
    dr = 1.0 + 0.033 * np.cos((2.0 * np.pi / 365.0) * doy)
    solar_dec = 0.409 * np.sin((2.0 * np.pi / 365.0) * doy - 1.39)
    ws = np.arccos(np.clip(-np.tan(phi) * np.tan(solar_dec), -1.0, 1.0))
    Gsc = 0.0820
    Ra = ((24.0 * 60.0) / np.pi) * Gsc * dr * (
        ws * np.sin(phi) * np.sin(solar_dec) + np.cos(phi) * np.cos(solar_dec) * np.sin(ws)
    )

    # Clear-sky solar radiation Rso and Net Radiation Rn (MJ/m^2/day)
    Rso = (0.75 + 2e-5 * z) * Ra
    albedo = 0.23
    Rns = (1.0 - albedo) * rs

    sigma = 4.903e-9  # Stefan-Boltzmann constant (MJ K^-4 m^-2 day^-1)
    tmax_k4 = (tmax + 273.16) ** 4
    tmin_k4 = (tmin + 273.16) ** 4
    rs_rso_ratio = np.clip(rs / np.maximum(Rso, 0.1), 0.0, 1.0)
    Rnl = sigma * ((tmax_k4 + tmin_k4) / 2.0) * (0.34 - 0.14 * np.sqrt(np.maximum(ea, 0.0))) * (1.35 * rs_rso_ratio - 0.35)

    Rn = Rns - Rnl
    G = 0.0  # Soil heat flux assumed 0 for daily step (FAO-56 standard)

    # FAO-56 Penman-Monteith Equation
    numerator = 0.408 * delta * (Rn - G) + gamma * (900.0 / (tmean + 273.0)) * u2 * (es - ea)
    denominator = delta + gamma * (1.0 + 0.34 * u2)
    et0 = np.maximum(numerator / denominator, 0.0)

    data["TMEAN"] = np.round(tmean, 3)
    data["ET0_MM_DAY"] = np.round(et0, 4)
    return data


# ==============================================================================
# STAGE 5: STATISTICAL ANALYSIS (NUMPY & PANDAS)
# ==============================================================================
def compute_descriptive_stats(series: pd.Series) -> dict:
    """
    Computes descriptive statistics, distribution shape, and IQR outlier counts
    using sample variance and sample standard deviation (ddof=1).
    """
    arr = series.dropna().to_numpy(dtype=float)
    n = int(arr.size)
    if n < 2:
        raise PipelineError("Insufficient sample size for statistical computation.")

    mean_val = float(np.mean(arr))
    median_val = float(np.median(arr))
    std_sample = float(np.std(arr, ddof=1))   # Sample standard deviation (n - 1)
    var_sample = float(np.var(arr, ddof=1))   # Sample variance (n - 1)

    q25, q75 = np.percentile(arr, [25, 75])
    iqr = float(q75 - q25)
    lower_fence = float(q25 - 1.5 * iqr)
    upper_fence = float(q75 + 1.5 * iqr)
    outliers_count = int(np.sum((arr < lower_fence) | (arr > upper_fence)))

    # Adjusted Fisher-Pearson sample skewness
    skewness = float(series.skew())

    return {
        "count": n,
        "mean": round(mean_val, 3),
        "median": round(median_val, 3),
        "std_sample": round(std_sample, 3),
        "var_sample": round(var_sample, 3),
        "min": round(float(np.min(arr)), 3),
        "max": round(float(np.max(arr)), 3),
        "iqr": round(iqr, 3),
        "skewness": round(skewness, 3),
        "outliers_iqr": outliers_count,
        "variance_convention": "Sample (ddof=1)",
    }


def compute_correlation_and_groups(df: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """
    Computes Pearson correlations with ET0 and compares ET0 across the two
    agroclimatic zones (Lowland Nueva Ecija vs. Highland Benguet).
    """
    et0_arr = df["ET0_MM_DAY"].to_numpy(dtype=float)
    rad_arr = df["ALLSKY_SFC_SW_DWN"].to_numpy(dtype=float)
    temp_arr = df["TMEAN"].to_numpy(dtype=float)
    rh_arr = df["RH2M"].to_numpy(dtype=float)

    correlations = {
        "et0_vs_solar_radiation_r": round(float(np.corrcoef(et0_arr, rad_arr)[0, 1]), 4),
        "et0_vs_mean_temp_r": round(float(np.corrcoef(et0_arr, temp_arr)[0, 1]), 4),
        "et0_vs_humidity_r": round(float(np.corrcoef(et0_arr, rh_arr)[0, 1]), 4),
    }

    group_rows = []
    for zone, group_df in df.groupby("ZONE"):
        stats = compute_descriptive_stats(group_df["ET0_MM_DAY"])
        stats["group"] = zone
        group_rows.append(stats)

    group_comparison_df = pd.DataFrame(group_rows)[
        ["group", "count", "mean", "median", "std_sample", "var_sample", "iqr", "skewness", "outliers_iqr"]
    ]
    return correlations, group_comparison_df


# ==============================================================================
# STAGE 6: GENERATE 3 STATIC GRAPHS & 2 PLAYABLE ANIMATIONS
def generate_static_charts(df: pd.DataFrame, output_dir: str) -> list[str]:
    """
    Generates three distinct static Matplotlib figures saved as high-DPI PNGs:
      1. Histogram of daily ET0 with mean and median markers
      2. Grouped Boxplot comparing Lowland vs Highland ET0
      3. Scatter plot of Solar Radiation vs ET0 colored by agroclimatic zone
    """
    os.makedirs(output_dir, exist_ok=True)
    saved_files = []

    # --- Chart 1: Histogram of Daily ET0 ---
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=150)
    ax.hist(df["ET0_MM_DAY"], bins=30, color="#2b7bba", edgecolor="white", alpha=0.85)
    mean_et = df["ET0_MM_DAY"].mean()
    med_et = df["ET0_MM_DAY"].median()
    ax.axvline(mean_et, color="#d95f02", linestyle="--", linewidth=2, label=f"Mean = {mean_et:.2f} mm/day")
    ax.axvline(med_et, color="#1b9e77", linestyle=":", linewidth=2, label=f"Median = {med_et:.2f} mm/day")
    ax.set_title("Distribution of Daily Reference Evapotranspiration (ET0)", fontsize=12, fontweight="bold")
    ax.set_xlabel("Reference Evapotranspiration ET0 (mm/day)")
    ax.set_ylabel("Frequency (Days)")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    chart1_path = os.path.join(output_dir, "chart1_et0_histogram.png")
    fig.tight_layout()
    fig.savefig(chart1_path)
    plt.close(fig)
    saved_files.append("chart1_et0_histogram.png")

    # --- Chart 2: Grouped Boxplot by Agroclimatic Zone ---
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=150)
    zones = sorted(df["ZONE"].unique())
    box_data = [df[df["ZONE"] == z]["ET0_MM_DAY"].values for z in zones]
    bp = ax.boxplot(box_data, tick_labels=zones, patch_artist=True, widths=0.45)
    colors = ["#4daf4a", "#377eb8"]
    for patch, color in zip(bp["boxes"], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.75)
    ax.set_title("Comparison of Daily ET0: Lowland vs. Highland Agro-Zones", fontsize=12, fontweight="bold")
    ax.set_ylabel("Reference Evapotranspiration ET0 (mm/day)")
    ax.grid(axis="y", alpha=0.3)
    chart2_path = os.path.join(output_dir, "chart2_zone_boxplot.png")
    fig.tight_layout()
    fig.savefig(chart2_path)
    plt.close(fig)
    saved_files.append("chart2_zone_boxplot.png")

    # --- Chart 3: Scatter Plot (Solar Radiation vs. ET0) ---
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=150)
    for zone, color in zip(zones, ["#e41a1c", "#377eb8"]):
        sub = df[df["ZONE"] == zone]
        ax.scatter(
            sub["ALLSKY_SFC_SW_DWN"],
            sub["ET0_MM_DAY"],
            alpha=0.55,
            s=18,
            color=color,
            label=f"{zone} (n={len(sub)})"
        )
    ax.set_title("Solar Irradiance vs. Reference Evapotranspiration (ET0)", fontsize=12, fontweight="bold")
    ax.set_xlabel("All-Sky Surface Shortwave Irradiance (MJ/m²/day)")
    ax.set_ylabel("Reference Evapotranspiration ET0 (mm/day)")
    ax.legend()
    ax.grid(True, alpha=0.3)
    chart3_path = os.path.join(output_dir, "chart3_radiation_scatter.png")
    fig.tight_layout()
    fig.savefig(chart3_path)
    plt.close(fig)
    saved_files.append("chart3_radiation_scatter.png")

    return saved_files


def generate_animations(df: pd.DataFrame, output_dir: str) -> list[str]:
    """
    Generates two distinct playable Plotly HTML animations with Play/Pause controls:
      1. Monthly Animated Scatter Progression (Mean Temp vs. ET0 across months)
      2. Monthly Animated Bar Comparison of Mean ET0 across Agroclimatic Zones
    """
    os.makedirs(output_dir, exist_ok=True)
    saved_anims = []

    monthly_df = (
        df.groupby(["YEAR_MONTH", "ZONE"], as_index=False)
        .agg(
            MEAN_ET0=("ET0_MM_DAY", "mean"),
            MEAN_TEMP=("TMEAN", "mean"),
            MEAN_RAD=("ALLSKY_SFC_SW_DWN", "mean"),
            DAYS=("ET0_MM_DAY", "count")
        )
        .sort_values(["YEAR_MONTH", "ZONE"])
    )

    # --- Animation 1: Monthly Scatter Progression (Temp vs ET0) ---
    fig1 = px.scatter(
        monthly_df,
        x="MEAN_TEMP",
        y="MEAN_ET0",
        animation_frame="YEAR_MONTH",
        animation_group="ZONE",
        color="ZONE",
        size="MEAN_RAD",
        hover_name="ZONE",
        range_x=[df["TMEAN"].min() - 1, df["TMEAN"].max() + 1],
        range_y=[0, df["ET0_MM_DAY"].max() + 1],
        labels={
            "MEAN_TEMP": "Monthly Mean Temperature (°C)",
            "MEAN_ET0": "Monthly Mean ET0 (mm/day)",
            "MEAN_RAD": "Solar Radiation (MJ/m²/day)"
        },
        title="Animated Monthly Climate Regime Shift: Temperature & Solar Radiation vs. ET0"
    )
    fig1.update_layout(height=480, margin=dict(l=40, r=40, t=60, b=40))
    anim1_path = os.path.join(output_dir, "anim1_monthly_regime.html")
    fig1.write_html(anim1_path, include_plotlyjs="cdn")
    saved_anims.append("anim1_monthly_regime.html")

    # --- Animation 2: Animated Monthly Zone Comparison Bar Chart ---
    fig2 = px.bar(
        monthly_df,
        x="ZONE",
        y="MEAN_ET0",
        color="ZONE",
        animation_frame="YEAR_MONTH",
        range_y=[0, monthly_df["MEAN_ET0"].max() + 1.2],
        text_auto=".2f",
        labels={
            "ZONE": "Agroclimatic Zone",
            "MEAN_ET0": "Monthly Mean ET0 (mm/day)"
        },
        title="Animated Monthly ET0 Progression: Lowland vs. Highland Agro-Zones"
    )
    fig2.update_layout(height=460, showlegend=False, margin=dict(l=40, r=40, t=60, b=40))
    anim2_path = os.path.join(output_dir, "anim2_zone_progression.html")
    fig2.write_html(anim2_path, include_plotlyjs="cdn")
    saved_anims.append("anim2_zone_progression.html")

    return saved_anims


# ==============================================================================
# STAGE 7 & 8: ORCHESTRATE FULL PIPELINE AND EXPORT RESULTS
# ==============================================================================
def run_full_pipeline(base_dir: str = ".") -> dict:
    """
    Runs the complete 8-stage AGR-01 pipeline, exports tables/plots/animations,
    and returns a structured dictionary ready for the Flask Research Dashboard.
    """
    data_dir = os.path.join(base_dir, "data")
    static_out = os.path.join(base_dir, "outputs", "static")
    anim_out = os.path.join(base_dir, "outputs", "animations")
    table_out = os.path.join(base_dir, "outputs", "tables")
    os.makedirs(table_out, exist_ok=True)

    # 1. Load & Standardize both locations
    df_lowland = load_nasa_power_csv(
        os.path.join(data_dir, "nueva_ecija_weather.csv"),
        zone_name="Lowland (Nueva Ecija)",
        latitude=15.58,
        elevation_m=35.0
    )
    df_highland = load_nasa_power_csv(
        os.path.join(data_dir, "benguet_weather.csv"),
        zone_name="Highland (Benguet)",
        latitude=16.45,
        elevation_m=1450.0
    )
    df_combined = pd.concat([df_lowland, df_highland], ignore_index=True)

    # 2. Filter & Clean
    df_clean, cleaning_summary = clean_weather_data(df_combined)

    # 3. Compute FAO-56 Penman-Monteith ET0
    df_analyzed = compute_fao56_et0(df_clean)

    # 4. Statistical Analysis
    et0_stats = compute_descriptive_stats(df_analyzed["ET0_MM_DAY"])
    temp_stats = compute_descriptive_stats(df_analyzed["TMEAN"])
    rad_stats = compute_descriptive_stats(df_analyzed["ALLSKY_SFC_SW_DWN"])
    correlations, group_df = compute_correlation_and_groups(df_analyzed)

    # 5. Generate Static Graphs & Playable Animations
    static_charts = generate_static_charts(df_analyzed, static_out)
    animations = generate_animations(df_analyzed, anim_out)

    # 6. Export Cleaned Dataset & Summary Tables
    df_analyzed.to_csv(os.path.join(table_out, "cleaned_et0_dataset.csv"), index=False)
    group_df.to_csv(os.path.join(table_out, "group_comparison_summary.csv"), index=False)

    summary_payload = {
        "topic_id": "AGR-01",
        "project_title": "Comparative Analysis of Reference Evapotranspiration (ET0) Across Lowland and Highland Agroclimatic Zones",
        "cleaning_summary": cleaning_summary,
        "et0_stats": et0_stats,
        "temp_stats": temp_stats,
        "rad_stats": rad_stats,
        "correlations": correlations,
        "group_comparison": group_df.to_dict(orient="records"),
        "static_charts": static_charts,
        "animations": animations,
        "preview_rows": df_analyzed[
            ["DATE", "ZONE", "SEASON", "T2M_MAX", "T2M_MIN", "RH2M", "ALLSKY_SFC_SW_DWN", "WS2M", "ET0_MM_DAY"]
        ].head(15).assign(DATE=lambda d: d["DATE"].dt.strftime("%Y-%m-%d")).to_dict(orient="records"),
    }

    with open(os.path.join(table_out, "analysis_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, indent=2)

    return summary_payload


if __name__ == "__main__":
    results = run_full_pipeline()
    print("Pipeline completed successfully!")
    print("Cleaning Summary:", results["cleaning_summary"])
    print("ET0 Stats:", results["et0_stats"])
    print("Correlations:", results["correlations"])
