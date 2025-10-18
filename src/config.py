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