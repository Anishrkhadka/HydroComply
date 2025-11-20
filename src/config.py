"""src/config.py  
Contains centralised configuration and colour information used throughout the project."""


HYDROLOGY_BASE = "https://environment.data.gov.uk/hydrology"

STATION_BASE = f"{HYDROLOGY_BASE}/id/stations.json"
READINGS_URL = f"{HYDROLOGY_BASE}/data/readings.json"

WATER_QUALITY_PROPERTIES = {
    "dissolved-oxygen",
    "turbidity",
    "temperature",
    "ammonium",
    "ph",
}

BRAND_COLOUR = {
    "ammonium": "#2E7D32",
    "dissolved-oxygen": "#1565C0",
    "turbidity": "#8E24AA",
    "temperature": "#EF6C00",
    "pH": "#6D4C41",
}

DQ_COLOUR = {
        'valid': '#2ca02c',
        'sparse': '#ff7f0e',
        'anomaly': '#d62728',
        'missing': '#c7c7c7'
    }

COMPIANCE_COLOUR = {
    "compliant": "#2ca02c",       
    "non-compliant": "#d62728",   
    "needs-review": "#ff7f0e",    
    "not-evaluated": "#c7c7c7",   
}