"""Streamlit UI for automating water-quality data downloads and compliance checks."""

from __future__ import annotations

import ast
from pathlib import Path
import pandas as pd

from src.station_catalog import fetch_full_water_quality_stations
from src.water_quality import (
    build_hourly_grid,
    fetch_station_readings_simple,
    save_station_list,
    tag_data_quality,
)


# Paths & constants
DATA_DIR = Path("data")
META_DIR = DATA_DIR / "meta"
CATALOG_CSV = META_DIR / "stations_water_quality.csv"
CATALOG_PARQUET = META_DIR / "stations_water_quality.parquet"
BRONZE_DIR = DATA_DIR / "bronze" / "water_quality" / "station"
SILVER_DIR = DATA_DIR / "silver" / "water_quality" / "station"
GOLD_DIR = DATA_DIR / "gold" / "water_quality" / "station"

# Helpers

def _parse_list_like(value):
    """Best-effort conversion of list-like strings to Python lists."""
    if isinstance(value, list):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return []
        try:
            parsed = ast.literal_eval(value)
        except (SyntaxError, ValueError):
            return [value]
        if isinstance(parsed, (list, tuple, set)):
            return [str(item) for item in parsed]
        return [str(parsed)]
    return [str(value)]


def normalise_catalog(df):
    """Ensure station catalogue has consistent types needed by the UI."""
    if df.empty:
        return df

    df = df.copy()
    df["label"] = df.get("label", "").fillna("")
    for col in ["overallEarliest", "overallLatest"]:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    df["overallEarliestDate"] = df["overallEarliest"].dt.date
    df["overallLatestDate"] = df["overallLatest"].dt.date

    if "observed_properties" in df.columns:
        df["observed_properties"] = df["observed_properties"].apply(_parse_list_like)

    return df


def load_catalog_from_disk():
    """Read the cached station catalogue if available."""
    if CATALOG_PARQUET.exists():
        return pd.read_parquet(CATALOG_PARQUET)
    if CATALOG_CSV.exists():
        return pd.read_csv(CATALOG_CSV)
    return pd.DataFrame()



def filter_valid_stations(df):
    """Keep only stations with both overallEarliest and overallLatest dates."""
    if df.empty:
        return df

    required = {"overallEarliestDate", "overallLatestDate"}
    if not required.issubset(df.columns):
        return pd.DataFrame()

    valid = df.dropna(subset=list(required)).copy()
    valid = valid[valid["overallEarliestDate"] <= valid["overallLatestDate"]]
    valid["label"] = valid["label"].replace("", pd.NA).fillna(valid["id"])
    valid = valid.sort_values(["label", "id"]).reset_index(drop=True)
    return valid


def preprocess_to_silver(station_id, raw_df):
    """Create hourly + DQ silver dataset if timestamps are present."""
    if raw_df.empty or "datetime_utc" not in raw_df.columns:
        return None


    raw_df = raw_df.copy()
  
    SILVER_DIR.mkdir(parents=True, exist_ok=True)
    silver_path = SILVER_DIR / f"{station_id}_readings.parquet"
    if silver_path.exists():
        return silver_path

    hourly = build_hourly_grid(raw_df)
  
    dq_df = tag_data_quality(hourly)
    dq_df.to_parquet(silver_path, index=False)
    return silver_path


def list_processed_stations():
    """Stations with preprocessed silver datasets."""
    if not SILVER_DIR.exists():
        return []
    return sorted(
        p.stem.replace("_readings", "")
        for p in SILVER_DIR.glob("*_readings.parquet")
        if p.is_file()
    )


def load_silver_dataset(station_id):
    """Load the silver (hourly + DQ) dataset for a station."""
    silver_path = SILVER_DIR / f"{station_id}_readings.parquet"
    if not silver_path.exists():
        raise FileNotFoundError(
            f"Silver dataset for station {station_id} not found at {silver_path}"
        )
    return pd.read_parquet(silver_path)


def persist_gold_results(station_id, results):
    """Persist compliance results to the gold layer."""
    GOLD_DIR.mkdir(parents=True, exist_ok=True)
    gold_path = GOLD_DIR / f"{station_id}_compliance_results.parquet"
    results.to_parquet(gold_path, index=False)
    return gold_path


def strip_timezone(df):
    """Return a copy with tz-aware datetime columns converted to naive."""
    df_copy = df.copy()
    datetime_cols = df_copy.select_dtypes(include=["datetimetz"]).columns
    for col in datetime_cols:
        df_copy[col] = df_copy[col].dt.tz_localize(None)
    return df_copy


def format_station_label(row):
    """Readable label for dropdowns."""
    label = row.get("label") or row.get("id") or "Unknown station"
    return f"{label} ({row.get('id', 'n/a')})"


def fetch_and_cache_catalog():
    """Fetch the latest station catalogue and persist it to disk."""
    stations = fetch_full_water_quality_stations()
    df = save_station_list(stations)
    return normalise_catalog(df)


def download_station_data(
    station_id,
    start_date,
    end_date,
):
    """Fetch readings for a station within the inclusive date range."""
    return fetch_station_readings_simple(
        station_notation=station_id,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
    )
