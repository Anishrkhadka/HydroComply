"""Streamlit UI for automating water-quality data downloads and compliance checks."""

from __future__ import annotations

import datetime as dt
import io
from pathlib import Path
import pandas as pd
import streamlit as st

from src.compliance_checks import check_compliance
from src.visualisations import plot_compliance_timeseries, plot_compliance_by_attribute
from src.app_services import (
    load_catalog_from_disk,
    normalise_catalog,
    filter_valid_stations,
    preprocess_to_silver,
    list_processed_stations,
    load_silver_dataset,
    persist_gold_results,
    strip_timezone,
    format_station_label,
    fetch_and_cache_catalog,
    download_station_data,
)


# Paths & constants
DATA_DIR = Path("data")
META_DIR = DATA_DIR / "meta"
CATALOG_CSV = META_DIR / "stations_water_quality.csv"
CATALOG_PARQUET = META_DIR / "stations_water_quality.parquet"
BRONZE_DIR = DATA_DIR / "bronze" / "water_quality" / "station"
SILVER_DIR = DATA_DIR / "silver" / "water_quality" / "station"
GOLD_DIR = DATA_DIR / "gold" / "water_quality" / "station"


# Streamlit layout
st.set_page_config(page_title="Water Quality Automation", layout="wide")

col1, col2 = st.columns([1, 4])
with col1:
    st.image("assets/logo.png")

st.markdown("## Water Quality Compliance Dashboard")
st.caption("Automate station downloads and downstream compliance checks.")


# Two main tabs: Download and Compliance
download_tab, compliance_tab = st.tabs(["Download", "Compliance"])

# Download tab will focus on station selection and data download
with download_tab:
    st.subheader("Station Catalogue Downloads")
    st.write(
        "Click the refresh button to update the monitoring station catalogue. "
        "After refreshing, you can download data from the listed monitoring stations."
    )


    refresh_catalog = st.button(
        "Refresh station catalogue",
        help="Fetch the latest station availability from the API and update the cache.",
    )

    if refresh_catalog:
        with st.spinner("Fetching station list from the API..."):
            catalog_df = fetch_and_cache_catalog()
        st.success(f"Fetched and cached {len(catalog_df)} stations.")
    else:
        catalog_df = load_catalog_from_disk()
        if catalog_df.empty:
            with st.spinner("No cached catalogue found. Fetching from the API..."):
                catalog_df = fetch_and_cache_catalog()
            st.success(f"Fetched and cached {len(catalog_df)} stations.")
        else:
            catalog_df = normalise_catalog(catalog_df)

    valid_df = filter_valid_stations(catalog_df)

    with st.expander("Station Summary"):
        st.markdown(
            f"""
            - Total cached stations: **{len(catalog_df)}**  
            - Stations with required data : **{len(valid_df)}**
            """
        )


    if valid_df.empty:
        st.warning("No stations with both overall earliest and latest dates were found. Try refreshing.")
    else:
        indexed = valid_df.set_index("id", drop=False)
        station_ids = indexed.index.tolist()
        
        st.subheader("Station List")
        st.write(
            "Select a monitoring station from the catalogue to download water quality data."
        )
        
        selected_station_id = st.selectbox(
            "",
            station_ids,
            format_func=lambda station_id: format_station_label(indexed.loc[station_id]),
        )

        station_row = indexed.loc[selected_station_id]
        observed_props = station_row.get("observed_properties", [])
        observed_props_str = ", ".join(observed_props) if observed_props else "n/a"

        status_cols = st.columns(3)
        status_cols[0].metric("Station ID", station_row["id"])
        status_cols[1].metric("Earliest data available", str(station_row["overallEarliestDate"]))
        status_cols[2].metric("Latest data available", str(station_row["overallLatestDate"]))

        st.markdown(f"**Data available :** {observed_props_str}")

        base_start = dt.date(2020, 1, 1)
        overall_earliest = station_row["overallEarliestDate"]
        if overall_earliest and overall_earliest > base_start:
            start_default = overall_earliest
        else:
            start_default = base_start

        base_end = dt.date(2025, 1, 1)
        overall_latest = station_row["overallLatestDate"]
        if overall_latest and overall_latest < base_end:
            end_default = overall_latest
        else:
            end_default = base_end

        if start_default > end_default:
            start_default = end_default

        date_range = st.date_input(
            "Date range (inclusive)",
            value=(start_default, end_default),
            min_value=station_row["overallEarliestDate"],
            max_value=station_row["overallLatestDate"],
        )

        if isinstance(date_range, tuple):
            start_date, end_date = date_range
        else:  # fallback when single date returned
            start_date = end_date = date_range

        if start_date > end_date:
            st.error("Start date must be on or before the end date.")
        else:
            output_path = BRONZE_DIR / f"{selected_station_id}_readings.parquet"
            file_exists = output_path.exists()

            if file_exists:
                st.info(f"Existing download detected at `{output_path}`. Delete the file to refresh.")
                silver_path = SILVER_DIR / f"{selected_station_id}_readings.parquet"
                if silver_path.exists():
                    st.success(f"Silver dataset already prepared at `{silver_path}`.")
                else:
                    st.warning(
                        "Bronze data exists but silver dataset is missing. "
                        "Delete the bronze file to trigger a fresh download and preprocessing."
                    )

            download_disabled = file_exists
            download_button = st.button(
                "Download & cache readings",
                type="primary",
                disabled=download_disabled,
            )

            if download_button:
                with st.spinner(
                    f"Downloading readings for {selected_station_id} "
                    f"from {start_date.isoformat()} to {end_date.isoformat()}..."
                ):
                    try:
                        readings_df = download_station_data(selected_station_id, start_date, end_date)
                    except Exception as exc: 
                        st.error(f"Download failed: {exc}")
                    else:
                        if readings_df.empty:
                            st.warning("No readings returned for the chosen window.")
                        else:
                            BRONZE_DIR.mkdir(parents=True, exist_ok=True)
                            readings_df.to_parquet(output_path, index=False)
                            st.success(
                                f"Saved {len(readings_df)} rows "
                                f"to `{output_path}`."
                            )
                            # Preprocess to silver
                            silver_path = preprocess_to_silver(selected_station_id, readings_df)
                            if silver_path:
                                st.success(f"Silver dataset updated at `{silver_path}`.")
                            else:
                                st.warning(
                                    "Silver preprocessing was skipped because timestamps were missing "
                                    "or the dataset is empty."
                                )
                            st.dataframe(
                                readings_df.head(50),
                                use_container_width=True,
                            )

# Compliance tab will focus on running compliance checks on preprocessed data
with compliance_tab:
    st.subheader("Compliance Checks")
    available_stations = list_processed_stations()

    if not available_stations:
        st.info(
            "No preprocessed stations detected in the silver layer. "
            "Download a station in the previous tab to generate the required inputs."
        )
    else:
        selected_station = st.selectbox(
            "Select a processed station",
            options=available_stations,
            index=0,
        )

        if selected_station:
            with st.spinner("Loading preprocessed (silver) dataset..."):
                try:
                    silver_df = load_silver_dataset(selected_station)
                except FileNotFoundError as exc:
                    st.error(str(exc))
                    silver_df = pd.DataFrame()

            if silver_df.empty:
                st.warning(
                    "Silver dataset is empty. Ensure the station has data in the selected window."
                )
            else:
                st.markdown(f"Loaded **{len(silver_df):,}** rows for station `{selected_station}`.")

                st.markdown(
                    """| **Determinand** | **Unit** | **Compliance Criteria** |
| --- | --- | --- |
| Dissolved Oxygen | mg/L | >4 |
| pH | – | >6.5 or <8.5 |
| Ammonium | mg/L | <0.5 |
| Turbidity | NTU | <25 |
| Temperature | °C | <20 |"""
                                    )

                cache = st.session_state.setdefault("compliance_cache", {})

                run_button = st.button("Run compliance evaluation", type="primary")

                # Compliance evaluation
                if run_button:
                    cache.pop(selected_station, None)
                    with st.spinner("Running compliance checks..."):
                        try:
                            compliance_df = check_compliance(silver_df)
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"Compliance evaluation failed: {exc}")
                            compliance_df = pd.DataFrame()
                        else:
                            if compliance_df.empty:
                                st.warning("No compliance results were produced for this station.")
                            else:
              
                                results = compliance_df.drop(columns=["compliance_flag", "property_clean", "zscore", "date"]).copy()
                                results["Comments"] = pd.NA

                                # Save compliance results to gold layer
                                gold_path = persist_gold_results(selected_station, results)

                                # Prepare Excel download
                                buffer = io.BytesIO()
                                results_for_excel = strip_timezone(results)
                                with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
                                    results_for_excel.to_excel(writer, index=False, sheet_name="compliance")
                                buffer.seek(0)

                                # Generate yearly summary
                                results["year"] = pd.to_datetime(results["datetime_utc"]).dt.year
                                summary_df = (
                                    results
                                    .groupby(["year", "observed_property"], dropna=False)
                                    .agg(
                                        n_total=("compliance_status", "size"),
                                        n_compliant=("compliance_status", lambda x: (x == "compliant").sum()),
                                        n_non_compliant=("compliance_status", lambda x: (x == "non-compliant").sum()),
                                        n_review=("compliance_status", lambda x: (x == "needs-review").sum()),
                                        n_not_evaluated=("compliance_status", lambda x: (x == "not-evaluated").sum()),
                                    )
                                    .reset_index()
                                )
                                summary_df["compliant_%"] = (summary_df["n_compliant"] / summary_df["n_total"] * 100).round(1)

                                # Save summary to gold as well
                                summary_path = persist_gold_results(selected_station, summary_df, name="compliance_summary")
                                results.drop(columns=["year"], inplace=True)

                                cache[selected_station] = {
                                    "compliance_df": compliance_df,
                                    "results": results,
                                    "gold_path": str(gold_path),
                                    "excel_bytes": buffer.getvalue(),
                                    "summary": summary_df,
                                }
                                st.success(f"Saved compliance results and summary to `{gold_path}` and  `{summary_path}`.")

                cached = cache.get(selected_station)

                if cached:
                    compliance_df = cached["compliance_df"]
                    summary_df = cached["summary"]
                    results = cached["results"]

                    props = sorted(
                        p for p in compliance_df["observed_property"].dropna().unique()
                    )
                    # Determinant-wise compliance chart
                    st.markdown("### Compliance Per Determinant Over Time ")
                    if props:
                        selected_prop = st.selectbox(
                            "Determinant for time-series chart",
                            options=props,
                            index=0,
                            key=f"compliance_prop_{selected_station}",
                        )
                
                        fig = plot_compliance_timeseries(
                            compliance_df,
                            station=selected_station,
                            prop=selected_prop,
                        )
                        st.plotly_chart(fig, use_container_width=True)
                    else:
                        st.info("No determinands found to chart.")
                    
                    # Yearly compliance summary
                    st.markdown("### Compliance percentage (Yearly) ")
                    fig_2 = plot_compliance_by_attribute(summary_df, 
                                                                title=f"Compliance percentage by determinand for station {selected_station}")
                    st.plotly_chart(fig_2, use_container_width=True)

                    st.markdown("### Compliance preview")
                    st.dataframe(results.head(100), use_container_width=True)

                    # User can load the 
                    st.download_button(
                        "Download results (Excel)",
                        data=cached["excel_bytes"],
                        file_name=f"{selected_station}_compliance_results.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                else:
                    st.info("Run the compliance evaluation to generate charts and downloads.")
