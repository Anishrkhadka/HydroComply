"""src/water_quality.py  
Contains utility functions for water quality compliance checks,
including data downloads from the Environment Agency hydrology site (https://environment.data.gov.uk/hydrology)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
import pandas as pd
import requests
from tqdm import tqdm
import numpy as np

from sklearn.preprocessing import RobustScaler
try: 
    from IPython.display import HTML, display 
except ImportError:
    HTML = display = None  


from src.config import HYDROLOGY_BASE, READINGS_URL, WATER_QUALITY_PROPERTIES


# Station metadata helpers
def _fetch_measure_lookup(station_notation):
    """
    Build a lookup of measure URI -> metadata required for enrichment.

    The readings endpoint only returns a measure URI, so we fetch the
    station's measures once and cache the notation, observed property,
    and human-readable unit name for later joins.
    """
    measures_url = f"{HYDROLOGY_BASE}/id/stations/{station_notation}/measures.json"

    response = requests.get(measures_url, params={"_limit": 1000}, timeout=30)
    response.raise_for_status()

    lookup = {}
    for item in response.json().get("items", []):
        measure_id = item.get("@id")
        if not measure_id:
            continue

        observed_property = None
        observed = item.get("observedProperty")
        if isinstance(observed, dict):
            observed_property = observed.get("@id")
            if observed_property:
                observed_property = observed_property.rsplit("/", 1)[-1]

        unit_label = item.get("unitName")
        if not unit_label:
            unit = item.get("unit")
            if isinstance(unit, dict):
                unit_uri = unit.get("@id")
                if unit_uri:
                    unit_label = unit_uri.rsplit("/", 1)[-1]

        lookup[measure_id] = {
            "measure_notation": item.get("notation"),
            "observed_property": observed_property,
            "unit": unit_label,
        }

    return lookup


def save_station_list(stations, output_dir = "data/meta"):
    """
    Persist the qualifying station list to CSV + Parquet for downstream use.
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    df_stations = pd.DataFrame(stations).copy()

    parquet_path = output_path / "stations_water_quality.parquet"

    df_stations.to_parquet(parquet_path, index=False)

    print(f" Saved {len(df_stations)} station records:")
    print(f" Parquet: {parquet_path}")

    return df_stations


# Date validation helpers
def _validate_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except Exception as exc: 
        raise ValueError("Dates must be YYYY-MM-DD") from exc


def _validate_range(start_date, end_date):
    start = _validate_date(start_date)
    end = _validate_date(end_date)
    if start > end:
        raise ValueError("Start date is after end date")
    return start, end


# Readings ingestion
# def fetch_station_readings_simple(
#     station_notation,
#     start_date,
#     end_date,
#     observed_properties= WATER_QUALITY_PROPERTIES,
#     period_seconds = 900, # 15 min
#     observation_type= None,
#     page_limit = 5000):
#     """
#     Pull readings for a single station across a date range.

#     Pagination is handled automatically by walking the API in batches sized
#     by the actual items returned, so the download continues even when the
#     service imposes lower per-call limits than requested.

#     Args:
#         station_notation: Hydrology station identifier.
#         start_date: Inclusive lower bound (YYYY-MM-DD).
#         end_date: Inclusive upper bound (YYYY-MM-DD).
#         observed_properties: Optional subset of determinand slugs to request.
#         period_seconds: Timeseries period in seconds (900 = 15 min).
#         observation_type: Optionally fix to "Measured" or "Qualified".
#         page_limit: Number of rows requested per API page (higher values reduce round-trips).
#         aggregate_to_daily: When True, returns daily aggregates instead of raw rows.
#     """
#     start, end = _validate_range(start_date, end_date)
#     observed_set = list(observed_properties)

#     query = [("station.notation", station_notation)]
#     for prop in observed_set:
#         query.append(("observedProperty", prop))
#     query += [
#         ("period", str(period_seconds)),
#         ("mineq-date", start.isoformat()),
#         ("max-date", end.isoformat()),
#         ("_limit", str(page_limit)),
#     ]
#     if observation_type:
#         query.append(("observationType", observation_type))

#     measure_lookup = _fetch_measure_lookup(station_notation)

#     frames: list[pd.DataFrame] = []
#     progress = tqdm(desc=f"Fetching {station_notation}", unit="page")

#     offset = 0
#     seen_offsets = set()

#     while True:
#         if offset in seen_offsets:
#             # Prevent potential infinite loops if the API ignores offsets.
#             break
#         seen_offsets.add(offset)

#         params = list(query) + [("_offset", str(offset))]

#         response = requests.get(READINGS_URL, params=params, timeout=60)
#         response.raise_for_status()

#         payload = response.json()
#         items = payload.get("items", [])
#         if not items:
#             break

#         page = pd.json_normalize(items).rename(columns={"dateTime": "datetime_utc"})
#         if "measure.@id" in page.columns:
#             page = page.rename(columns={"measure.@id": "measure_uri"})
#             page["measure_notation"] = page["measure_uri"].str.rsplit("/", n=1).str[-1]
#             page["observed_property"] = page["measure_uri"].map(
#                 lambda uri: measure_lookup.get(uri, {}).get("observed_property") if uri else None
#             )
#             page["unit"] = page["measure_uri"].map(
#                 lambda uri: measure_lookup.get(uri, {}).get("unit") if uri else None
#             )
#         else:
#             page["measure_uri"] = None
#             page["measure_notation"] = None

#         page["station_notation"] = station_notation
#         page["datetime_utc"] = pd.to_datetime(page["datetime_utc"], utc=True, errors="coerce")
#         frames.append(page)

#         progress.update(1)

#         batch_size = len(items)
#         offset += batch_size

#         if batch_size < page_limit:
#             break

#     progress.close()

#     if not frames:
#         return pd.DataFrame(
#             columns=[
#                 "datetime_utc",
#                 "date",
#                 "station_notation",
#                 "observed_property",
#                 "unit",
#                 "value",
#                 "quality",
#                 "measure_notation",
#             ]
#         )

#     tidy = pd.concat(frames, ignore_index=True, sort=False)
#     tidy["date"] = tidy["datetime_utc"].dt.date

#     cols = [
#         "datetime_utc",
#         "date",
#         "station_notation",
#         "observed_property",
#         "unit",
#         "value",
#         "quality",
#         "measure_notation",
#     ]
#     cols = [c for c in cols if c in tidy.columns]
#     return tidy[cols].sort_values(["observed_property", "datetime_utc"])


# Readings ingestion
def fetch_station_readings(
    station_notation,
    start_date,
    end_date,
    observed_properties=WATER_QUALITY_PROPERTIES,
    period_seconds=900,          # 15 min
    page_limit=5000,
):
    """
    Fetch water-quality readings for a single monitoring station
    across a given date range.

    The function automatically handles pagination by using the number
    of records actually returned each time. This ensures it continues
    fetching even if the service imposes smaller per-call limits.

    Args:
        station_notation: Hydrology station identifier.
        start_date: Inclusive lower bound (YYYY-MM-DD).
        end_date: Inclusive upper bound (YYYY-MM-DD).
        observed_properties: Optional list of determinand slugs to request.
        period_seconds: Time-series period in seconds (900 = 15 min).
        observation_type: Optionally fix to "Measured" or "Qualified".
        page_limit: Number of rows requested per API page.
    """

    # Validate date range 
    start, end = _validate_range(start_date, end_date)
    observed_list = list(observed_properties)

    # Build base query parameters
    query = [
        ("station.notation", station_notation),
        ("period", period_seconds),
        ("mineq-date", start.isoformat()),
        ("max-date", end.isoformat()),
        ("_limit", page_limit),
    ]

    # Add observed properties (API requires multiple params with same name)
    for prop in observed_list:
        query.append(("observedProperty", prop))

    # Prepare measure lookup for later enrichment
    measure_lookup = _fetch_measure_lookup(station_notation)

    all_pages = []                     # list of DataFrames for each page
    progress = tqdm(desc=f"Fetching {station_notation}", unit="page")

    offset = 0
    seen_offsets = set()               # protect against API ignoring _offset

    # Fetch data page by page
    with requests.Session() as session:
        while True:
            if offset in seen_offsets:
                break  # avoid infinite loops
            seen_offsets.add(offset)

            params = list(query) + [("_offset", offset)]
            response = session.get(READINGS_URL, params=params, timeout=60)
            response.raise_for_status()

            data = response.json().get("items", [])
            if not data:
                break

            # Convert JSON to DataFrame
            page_df = pd.json_normalize(data).rename(columns={"dateTime": "datetime_utc"})

            # If measure info exists, extract and enrich it
            if "measure.@id" in page_df.columns:
                page_df = page_df.rename(columns={"measure.@id": "measure_uri"})
                page_df["measure_notation"] = page_df["measure_uri"].str.rsplit("/", n=1).str[-1]

                # Add observed_property and unit using the lookup table
                def lookup_field(uri, key):
                    return measure_lookup.get(uri or "", {}).get(key)

                page_df["observed_property"] = page_df["measure_uri"].map(lambda u: lookup_field(u, "observed_property"))
                page_df["unit"] = page_df["measure_uri"].map(lambda u: lookup_field(u, "unit"))
            else:
                # Fill defaults if no measure info present
                page_df["measure_uri"] = None
                page_df["measure_notation"] = None
                page_df["observed_property"] = None
                page_df["unit"] = None

            # Add metadata
            page_df["station_notation"] = station_notation
            page_df["datetime_utc"] = pd.to_datetime(page_df["datetime_utc"], utc=True, errors="coerce")

            all_pages.append(page_df)
            progress.update(1)

            # Advance offset by number of rows returned
            batch_size = len(data)
            offset += batch_size

            # If the batch was smaller than our limit, we've reached the end
            if batch_size < page_limit:
                break

    progress.close()

    # Combine pages into a single DataFrame
    if not all_pages:
        return pd.DataFrame(
            columns=[
                "datetime_utc",
                "date",
                "station_notation",
                "observed_property",
                "unit",
                "value",
                "quality",
                "measure_notation",
            ]
        )

    station_readings = pd.concat(all_pages, ignore_index=True, sort=False)
    station_readings["date"] = station_readings["datetime_utc"].dt.date

    # Select and order key columns
    columns = [
        "datetime_utc",
        "date",
        "station_notation",
        "observed_property",
        "unit",
        "value",
        "quality",
        "measure_notation",
    ]
    columns = [c for c in columns if c in station_readings.columns]

    # Final output
    return station_readings[columns].sort_values(["observed_property", "datetime_utc"])



# Notebook convenience helpers
def display_df(df, sample = None, max_height = "400px", max_width = "100%"):
    """
    Render a DataFrame in a scrollable HTML container (Notebook convenience).
    """
    df_to_show = df.sample(sample) if sample else df
    html = f"""
        <div style="max-height:{max_height}; max-width:{max_width}; overflow:auto; border:1px solid #ccc; padding:10px;">
            {df_to_show.to_html(max_rows=1000, max_cols=1000)}
        </div>
    """
    display(HTML(html))


def normalise_units(df):
    """
    Standardise unit labels (lowercase, ASCII-safe replacements).
    """
    df = df.copy()
    df["unit"] = df["unit"].astype(str).str.strip().str.lower()

    replacements = {
        "°c": "deg_c",
        "mg/l": "mg_l",
        "μg/l": "ug_l",
        "µg/l": "ug_l",
        "us": "micro_siemens",
        "ntu": "ntu",
        "none": "",
        "nan": "",
        "": "",
    }
    df["unit"] = df["unit"].replace(replacements, regex=False)

    return df


def _most_frequent(series):
    """Return the most frequent non-null value; fallback to first non-null."""
    s = series.dropna()
    if s.empty:
        return None
    mode = s.mode()
    return mode.iloc[0] if not mode.empty else s.iloc[0]

# def build_hourly_grid(
#     df,
#     start= "2020-01-01 00:00:00+00:00",
#     end = "2025-01-01 23:00:00+00:00",
#     freq = "1h",
#     agg= "mean"):
#     """
#     Fix time for mixed-interval water-quality data.

#     Parameters
#     df : DataFrame
#         Columns required: ['datetime_utc','station_notation','observed_property','unit','value'].
#         Extra columns are ignored.
#     start, end : str or Timestamp (UTC or naive)
#         Inclusive window for the output grid. If naive, assumed UTC.
#     freq : str
#         Output frequency, default '1H'.
#     agg : str or callable
#         Aggregation for downsampling within each bin (e.g., 'mean', 'median', np.nanmedian, etc.).

#     Returns
#     DataFrame
#         Columns:
#         - datetime_utc (tz-aware UTC)
#         - date (date component in local UTC day)
#         - station_notation
#         - observed_property
#         - unit
#         - value (aggregated onto freq grid)
#         - n_obs (count of raw points contributing to the bin)
#     """
 
#     # UTC tz-aware timestamps
#     ts = pd.to_datetime(df["datetime_utc"], utc=True, errors="coerce")
#     df = df.copy()
#     df["datetime_utc"] = ts
#     df = df.dropna(subset=["datetime_utc"])  # drop rows that failed to parse

#     # Filter window
#     start = pd.Timestamp(start, tz="UTC") if pd.Timestamp(start).tzinfo is None else pd.Timestamp(start).tz_convert("UTC")
#     end   = pd.Timestamp(end,   tz="UTC") if pd.Timestamp(end).tzinfo   is None else pd.Timestamp(end).tz_convert("UTC")
#     df = df[(df["datetime_utc"] >= start) & (df["datetime_utc"] <= end)]

#     # Build the full time axis
#     full_time = pd.date_range(start=start, end=end, freq=freq, tz="UTC")

#     # Picks the most frequent unit within each group
#     unit_map = (
#         df.groupby(["station_notation","observed_property"])["unit"]
#           .apply(_most_frequent)
#           .rename("unit")
#           .reset_index()
#     )

#     # Resample to the target grid with counts for DQ later
#     # We use groupby+apply to ensure every group is reindexed to the full grid.
#     df_sorted = df.sort_values("datetime_utc")
#     g = df_sorted.set_index("datetime_utc").groupby(["station_notation","observed_property"], sort=False)

#     def resample_group(s):
#         r = s.resample(freq)
#         out = pd.DataFrame({
#             "value": r.aggregate(agg),
#             "n_obs": r.count()
#         })
#         # Reindex to full grid to force explicit missing hours
#         return out.reindex(full_time)

#     resampled = g["value"].apply(resample_group)
#     # Tidy up the MultiIndex produced by groupby.apply
#     resampled = resampled.reset_index(names=["station_notation","observed_property","datetime_utc"])

#     # Attach units and a date utc column
#     out = (
#         resampled
#         .merge(unit_map, on=["station_notation","observed_property"], how="left")
#         .sort_values(["station_notation","observed_property","datetime_utc"])
#     )
#     out["date"] = out["datetime_utc"].dt.date

#     # Order columns
#     out = out[["datetime_utc","date","station_notation","observed_property","unit","value","n_obs"]]

#     return out

def build_hourly_grid(
    df,
    start="2020-01-01 00:00:00+00:00",
    end="2025-01-01 23:00:00+00:00",
    freq="1h",
    agg="mean",
):
    """
    Regularise mixed-interval water-quality data onto a fixed time grid.
    """

    # Helpers
    def _as_utc(ts):
        ts = pd.Timestamp(ts)
        return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")

    # Ensure timestamps are tz-aware UTC 
    df = df.copy()
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True, errors="coerce")
    df = df.dropna(subset=["datetime_utc"])  # drop rows that failed to parse

    # Filter to requested window (inclusive)
    start_utc = _as_utc(start)
    end_utc = _as_utc(end)
    df = df[(df["datetime_utc"] >= start_utc) & (df["datetime_utc"] <= end_utc)]

    # Build the full time grid
    time_grid = pd.date_range(start=start_utc, end=end_utc, freq=freq, tz="UTC")

    # Pick the most frequent unit per (station, property) 
    unit_by_group = (
        df.groupby(["station_notation", "observed_property"])["unit"]
          .apply(_most_frequent)
          .rename("unit")
          .reset_index()
    )

    # Resample each (station, property) to the target grid
    df = df.sort_values("datetime_utc")
    group = df.set_index("datetime_utc").groupby(
        ["station_notation", "observed_property"], sort=False
    )

    def _resample_series(s):
        r = s.resample(freq)
        out = pd.DataFrame({
            "value": r.aggregate(agg),
            "n_obs": r.count(),   # number of non-NA values in the bin
        })
        # Force explicit missing intervals across the whole window
        return out.reindex(time_grid)

    resampled = group["value"].apply(_resample_series)

    # Flatten the MultiIndex produced by groupby.apply
    resampled = resampled.reset_index(
        names=["station_notation", "observed_property", "datetime_utc"]
    )

    # Attach units and tidy columns
    out = (
        resampled
        .merge(unit_by_group, on=["station_notation", "observed_property"], how="left")
        .sort_values(["station_notation", "observed_property", "datetime_utc"])
    )
    out["date"] = out["datetime_utc"].dt.date

    return out[[
        "datetime_utc",
        "date",
        "station_notation",
        "observed_property",
        "unit",
        "value",
        "n_obs",
    ]]


def _mode_ignore_nan(s):
    s = s.dropna()
    if s.empty:
        return None
    m = s.mode()
    return float(m.iloc[0]) if not m.empty else float(s.iloc[0])


# median and interquartile range (IQR)
def _robust_zscore(x):
    scaler = RobustScaler(with_centering=True, with_scaling=True, quantile_range=(25.0, 75.0))
    # Reshape to 2D for scikit
    arr = np.array(x).reshape(-1, 1)
    zs = scaler.fit_transform(arr)
    return pd.Series(zs.flatten(), index=x.index)


# def data_quality_check_and_label(
#     hourly,
#     *,
#     min_coverage_fraction = 0.75,
#     zscore_threshold = 3,
#     require_coverage_for_anomaly = True):
#     """
#     Add data-quality tags to an hourly grid.

#     Parameters
#     hourly 
#         Output of build_hourly_grid(...). Must include columns:
#         ['datetime_utc','station_notation','observed_property','unit','value','n_obs'].
#     min_coverage_fraction : float
#         Minimum fraction of expected samples-per-hour required to avoid 'sparse'.
#         Example: for a 15-minute sensor (expected 4/h), with 0.75 you need ≥3 points.
#     zscore_threshold : float
#         |z| above this threshold is flagged an anomaly.
#     require_coverage_for_anomaly : bool
#         If True, only flag anomaly when coverage >= min_coverage_fraction
#         (helps avoid spurious anomalies from 1 stray point).

#     Returns
    
#     """

#     df = hourly.copy()

#     # Expected samples per hour inferred per (station, property)
#     exp = (
#         df.groupby(["station_notation","observed_property"], as_index=False)["n_obs"]
#           .agg(expected_per_hour=_mode_ignore_nan)
#     )
#     df = df.merge(exp, on=["station_notation","observed_property"], how="left")

#     # Fallbacks if expected_per_hour is missing/zero
#     df["expected_per_hour"] = df["expected_per_hour"].where(df["expected_per_hour"].notna(), 1.0)
#     df.loc[df["expected_per_hour"] <= 0, "expected_per_hour"] = 1.0

#     # Coverage fraction and coverage flag
#     df["coverage"] = df["n_obs"] / df["expected_per_hour"]

#     # Normalise minor float jitter
#     df.loc[df["coverage"] > 1.0, "coverage"] = 1.0

#     # 'missing' if no contributing points OR value is NaN
#     missing_mask = (df["n_obs"].fillna(0) == 0) | (df["value"].isna())
#     sparse_mask = (~missing_mask) & (df["coverage"] < min_coverage_fraction)
#     ok_mask = (~missing_mask) & (~sparse_mask)

#     df["coverage_flag"] = np.where(missing_mask, "missing",
#                             np.where(sparse_mask, "sparse", "ok"))

#     df["zscore"] = (
#         df.groupby(["station_notation","observed_property"], group_keys=False)["value"]
#           .apply(_robust_zscore)
#     )

#     # Anomaly flag
#     anomaly_mask = df["zscore"].abs() > zscore_threshold
#     if require_coverage_for_anomaly:
#         anomaly_mask = anomaly_mask & ok_mask

#     df["anomaly_flag"] = anomaly_mask.fillna(False)

#     # Single dq_status with clear precedence
#     #    missing > anomaly > sparse > valid
#     dq = np.where(missing_mask, "missing",
#          np.where(df["anomaly_flag"], "anomaly",
#          np.where(sparse_mask, "sparse", "valid")))
#     df["dq_status"] = dq

#     # Order columns
#     col_order = [
#         "datetime_utc","date","station_notation","observed_property","unit",
#         "value","n_obs","expected_per_hour","coverage",
#         "zscore","anomaly_flag","coverage_flag","dq_status"
#     ]
#     # Include 'date' if present; otherwise skip
#     cols_present = [c for c in col_order if c in df.columns]
#     df = df[cols_present]

#     return df


def data_quality_check_and_label(
    hourly,
    *,
    min_coverage_fraction=0.75,
    zscore_threshold=3,
    require_coverage_for_anomaly=True,
):
    """
    Add data-quality tags to an hourly grid.

    How it works (per station & property):
      1) Infers expected samples per hour from the modal value of n_obs.
      2) Computes coverage = n_obs / expected_per_hour.
         - coverage_flag: missing (no points or NaN value), sparse (< min_coverage_fraction), else ok.
      3) Computes a robust z-score for value (via _robust_zscore).
         - anomaly_flag: |z| > zscore_threshold (optionally only when coverage is valid).
      4) Combines to a single dq_status with precedence:
           missing > anomaly > sparse > valid
    """
    df = hourly.copy()

    # 1) Expected samples per hour inferred per (station, property)
    expected = (
        df.groupby(["station_notation", "observed_property"], as_index=False)["n_obs"]
          .agg(expected_per_hour=_mode_ignore_nan)
    )
    df = df.merge(expected, on=["station_notation", "observed_property"], how="left")

    # Fallbacks if expectation is missing/zero
    df["expected_per_hour"] = df["expected_per_hour"].where(df["expected_per_hour"].notna(), 1.0)
    df.loc[df["expected_per_hour"] <= 0, "expected_per_hour"] = 1.0

    # 2) Coverage: how much of the hour is actually observed?
    df["coverage"] = df["n_obs"] / df["expected_per_hour"]
    df.loc[df["coverage"] > 1.0, "coverage"] = 1.0 

    # Coverage flags
    is_missing = (df["n_obs"].fillna(0) == 0) | (df["value"].isna())
    is_sparse  = (~is_missing) & (df["coverage"] < min_coverage_fraction)
    is_valid   = (~is_missing) & (~is_sparse)

    df["coverage_flag"] = np.where(
        is_missing, "missing",
        np.where(is_sparse, "sparse", "ok")
    )

    # 3) MAD/IQR z-score per group
    df["zscore"] = (
        df.groupby(["station_notation", "observed_property"], group_keys=False)["value"]
          .apply(_robust_zscore)
    )

    # 4) Anomaly flag
    is_anomaly = df["zscore"].abs() > zscore_threshold
    # Only call something an anomaly if the data coverage is good enough.
    if require_coverage_for_anomaly:
        is_anomaly = is_anomaly & is_valid
    df["anomaly_flag"] = is_anomaly.fillna(False)

    # Single status with clear precedence: missing > anomaly > sparse > valid
    df["dq_status"] = np.where(
        is_missing, "missing",
        np.where(df["anomaly_flag"], "anomaly",
        np.where(is_sparse, "sparse", "valid"))
    )

    # Final column order
    preferred_order = [
        "datetime_utc", "date", "station_notation", "observed_property", "unit",
        "value", "n_obs", "expected_per_hour", "coverage",
        "zscore", "anomaly_flag", "coverage_flag", "dq_status"
    ]

    return df[preferred_order]

