import plotly.express as px
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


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

def plot_data_quality(df, station, prop, show_zscore=False):
  
    dsub = df[(df.station_notation == station) & (df.observed_property == prop)].copy()
    if dsub.empty:
        print(f"No data for {station}/{prop}")
        return

    dsub = dsub.sort_values('datetime_utc')

    color_map = {
        'valid': 'grey',
        'sparse': 'orange',
        'anomaly': 'red',
        'missing': 'lightgrey'
    }

    fig = px.scatter(
        dsub,
        x='datetime_utc',
        y='value',
        color='dq_status',
        color_discrete_map=color_map,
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

    # ----- OPTIONAL Z-SCORE PLOT -----
    if show_zscore and 'zscore' in dsub.columns:
        # Create subplots with secondary y-axis
        fig2 = make_subplots(rows=2, cols=1,
                             shared_xaxes=True,
                             vertical_spacing=0.05,
                             row_heights=[0.7, 0.3],
                             subplot_titles=(f"{station} — {prop}", "Z-scores"))

        # top: values with dq colours
        for status, col in color_map.items():
            subset = dsub[dsub['dq_status'] == status]
            fig2.add_trace(go.Scatter(
                x=subset['datetime_utc'],
                y=subset['value'],
                mode='markers',
                name=status,
                marker=dict(color=col, size=5),
                showlegend=True
            ), row=1, col=1)

        # thin grey line connecting
        fig2.add_trace(go.Scatter(
            x=dsub['datetime_utc'],
            y=dsub['value'],
            mode='lines',
            line=dict(color='lightgrey', width=0.5),
            name='trend',
            showlegend=False
        ), row=1, col=1)

        # bottom: zscore trace + threshold lines
        fig2.add_trace(go.Scatter(
            x=dsub['datetime_utc'],
            y=dsub['zscore'],
            mode='lines',
            name='z-score',
            line=dict(color='steelblue', width=1)
        ), row=2, col=1)

        for thr in [3, -3]:
            fig2.add_hline(y=thr, line_dash="dash", line_color="red", row=2, col=1)

        fig2.update_yaxes(title_text=f"Value ({dsub['unit'].dropna().unique()[0] if dsub['unit'].notna().any() else ''})", row=1, col=1)
        fig2.update_yaxes(title_text="z-score", row=2, col=1)
        fig2.update_xaxes(title_text="Datetime (UTC)", row=2, col=1)
        fig2.update_layout(template="plotly_white", height=700, hovermode="x unified")

        return fig2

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

    if sub.empty:
        raise ValueError(f"No rows for station={station!r}, prop={prop!r}")

    colour_map = {
        "compliant": "#2ca02c",       # green
        "non-compliant": "#d62728",   # red
        "needs-review": "#ff7f0e",    # orange
        "not-evaluated": "#c7c7c7",   # grey
    }

    fig = px.scatter(
        sub, x="datetime_utc", y="value",
        color="compliance_status",
        color_discrete_map=colour_map,
        hover_data={
            "datetime_utc": True,
            "value": True,
            "compliance_status": True,
            "dq_status": True if "dq_status" in sub.columns else False,
        },
        title=f"{station} — {prop}"
              + (f" ({sub['unit'].dropna().iloc[0]})" if sub['unit'].notna().any() else "")
    )

    # thin grey trend line (ignores NaNs)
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
