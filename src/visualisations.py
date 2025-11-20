"""src/visualisation.py  
Contains functions for generating plots using Plotly."""


import plotly.express as px
import pandas as pd
import plotly.graph_objects as go
from src.config import BRAND_COLOUR, DQ_COLOUR, COMPIANCE_COLOUR

# Water quality data plot
def plot_station_data(df, station_id):

    data = df[df["station_notation"] == station_id].copy()
    data["datetime_utc"] = pd.to_datetime(data["datetime_utc"], errors="coerce")
    data = data.sort_values(["observed_property", "datetime_utc"])

    # label mapping 
    label_map = {
        "dissolved-oxygen": "Dissolved Oxygen",
        "ammonium": "Ammonium",
        "turbidity": "Turbidity",
        "temperature": "Temperature",
        "ph": "pH",
    }

    # Replace with labels
    data["observed_property"] = data["observed_property"].replace(label_map)

    # line chart
    fig = px.line(
        data,
        x="datetime_utc",
        y="value",
        color="observed_property",
        title=f"Water Quality Trends for Station {station_id}",
        labels={"value": "Measured Value", "datetime_utc": "Date/Time (UTC)"}
    )

    fig.update_layout(
        legend_title_text="Determinands",
        template="plotly_white",
        hovermode="x unified",
        height=500,
    )

    return fig

# Data Quality plot
def plot_data_quality(df, station, prop):
  
    dsub = df[(df.station_notation == station) & (df.observed_property == prop)].copy()
    if dsub.empty:
        print(f"No data for {station}/{prop}")
        return

    dsub = dsub.sort_values('datetime_utc')

    fig = px.scatter(
        dsub,
        x='datetime_utc',
        y='value',
        color='dq_status',
        color_discrete_map=DQ_COLOUR,
        hover_data={
            'datetime_utc': True,
            'value': True,
            'dq_status': True,
            'coverage': True,
            'zscore': ':.2f'
        },
        title=f"{station} — {prop} ({dsub['unit'].dropna().unique()[0] if dsub['unit'].notna().any() else ''})"
    )

    # Add line trace to connect valid/sparse/anomaly (ignore missing)
    fig.add_trace(go.Scatter(
        x=dsub.loc[dsub['dq_status'] != 'missing', 'datetime_utc'],
        y=dsub.loc[dsub['dq_status'] != 'missing', 'value'],
        mode='lines',
        line=dict(color='lightgrey', width=0.7),
        name='trend'
    ))

    fig.update_layout(
        xaxis_title="Datetime (UTC)",
        yaxis_title=f"Value ({dsub['unit'].dropna().unique()[0] if dsub['unit'].notna().any() else ''})",
        legend_title="DQ Status",
        template="plotly_white",
        hovermode="x unified"
    )

    return fig

# compliance band helper 
def _band_for(prop):
    p = str(prop).strip().lower()
    if p in ("dissolved-oxygen"):
        return {"mode":"min", "y0":4.0, "y1":None, "label":"> 4"}          # pass if >4
    if p == "ph":
        return {"mode":"range", "y0":6.5, "y1":8.5, "label":"6.5 – 8.5"}   # pass if between
    if p == "ammonium":
        return {"mode":"max", "y0":0.0, "y1":0.5, "label":"< 0.5"}         # pass if <0.5
    if p == "turbidity":
        return {"mode":"max", "y0":0.0, "y1":25.0, "label":"< 25"}         # pass if <25
    if p == "temperature":
        return {"mode":"max", "y0":0.0, "y1":20.0, "label":"< 20"}         # pass if <20
    return None

def plot_compliance_timeseries(df_with_compliance,
                               station, prop,
                               show_band = True):
    sub = df_with_compliance[
        (df_with_compliance["station_notation"] == station) &
        (df_with_compliance["observed_property"].str.lower() == prop.lower())
    ].sort_values("datetime_utc").copy()

    fig = px.scatter(
        sub, x="datetime_utc", y="value",
        color="compliance_status",
        color_discrete_map=COMPIANCE_COLOUR,
        hover_data={
            "datetime_utc": True,
            "value": True,
            "compliance_status": True,
            "dq_status": True if "dq_status" in sub.columns else False,
        },
        title=f"{station} — {prop}"
              + (f" ({sub['unit'].dropna().iloc[0]})" if sub['unit'].notna().any() else "")
    )

    # thin grey trend line
    fig.add_trace(go.Scatter(
        x=sub["datetime_utc"], y=sub["value"],
        mode="lines", line=dict(width=1), name="trend",
        hoverinfo="skip", line_color="#dddddd", showlegend=False
    ))

    # shaded compliance band
    if show_band:
        band = _band_for(prop)
        if band:
            if band["mode"] == "range":
                fig.add_hrect(y0=band["y0"], y1=band["y1"],
                              fillcolor="rgba(0,200,0,0.10)", line_width=0,
                              annotation_text=f"Compliant band {band['label']}",
                              annotation_position="top left")
            elif band["mode"] == "max":          # compliant below y1
                fig.add_hrect(y0=band["y0"], y1=band["y1"],
                              fillcolor="rgba(0,200,0,0.10)", line_width=0,
                              annotation_text=f"Compliant ≤ {band['y1']}",
                              annotation_position="top left")
            elif band["mode"] == "min":          # compliant above y0
                fig.add_hline(y=band["y0"], line_dash="dash",
                              annotation_text=f"Compliant > {band['y0']}",
                              annotation_position="top left")

    fig.update_layout(template="plotly_white",
                      xaxis_title="Datetime (UTC)",
                      yaxis_title=f"Value ({sub['unit'].dropna().iloc[0]})" if sub['unit'].notna().any() else "Value",
                      legend_title="Compliance")
    return fig

# Water quality compliance plot
def plot_compliance_by_attribute(
    summary,
    *,
    show_values = True,
    year_order= None,
    property_order = None,
    colours = BRAND_COLOUR,
    title = "Compliance percentage by attribute and year",
    height= 520,
):
    
    df = summary.copy()
    year_order = sorted(pd.to_numeric(df["year"]).unique().tolist())

    order_df = (
        df.groupby("observed_property", as_index=False)["compliant_%"].mean()
            .sort_values("compliant_%", ascending=False)
    )
    property_order = order_df["observed_property"].tolist()


    # Build the bar chart
    fig = px.bar(
        df,
        x="year",
        y="compliant_%",
        color="observed_property",
        category_orders={"year": year_order, "observed_property": property_order},
        color_discrete_map=colours,
        barmode="group",
        text="compliant_%",
        title=title,
    )

    # Value labels
    if show_values:
        fig.update_traces(
            texttemplate="%{text:.1f}%",
            textposition="outside",
            cliponaxis=False,
            selector=dict(type="bar"),
        )
        # Hide labels where bar < 6% 
        small_mask = df["compliant_%"] < 6
        if small_mask.any():
            fig.update_traces(
                textposition="auto",
                selector=dict(type="bar"),
            )
    else:
        fig.update_traces(text=None)

    # Axes & layout
    fig.update_layout(
        template="plotly_white",
        height=height,
        bargap=0.15,
        legend_title="Observed property",
        xaxis_title="Year",
        yaxis_title="Compliant (%)",
        uniformtext_minsize=8,
        uniformtext_mode="hide",
        margin=dict(l=60, r=20, t=60, b=40),
    )
    fig.update_yaxes(range=[0, 100], ticksuffix="%", griddash="dot", dtick=10)

    fig.update_traces(
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "Year: %{x}<br>"
            "Compliant: %{y:.1f}%<extra></extra>"
        ),
        customdata=df[["observed_property"]],
    )

    return fig
