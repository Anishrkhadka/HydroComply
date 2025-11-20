"""src/station_catalog.py  
Handles functions for identifying required stations with relevant data (WATER_QUALITY_PROPERTIES) for the compliance check project.  
Generates a metadata table with station information under the data/meta layer."""


import datetime as dt
import requests

from src.config import HYDROLOGY_BASE, STATION_BASE, WATER_QUALITY_PROPERTIES

def _intervals_overlap(opened,closed,start,end):
    # if opened is none we assume, station has always been open 
    opened = opened or dt.date.min
    # if closed is none, we assume is open
    closed = closed or dt.date.max
    return not (closed < start or opened > end)


def _parse_date(value):
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def _parse_timestamp(value):
    if not value:
        return None
    try:
        if "T" in value:
            # convert utc (Z) to python format. 
            cleaned = value.replace("Z", "+00:00")
            return dt.datetime.fromisoformat(cleaned).date()
        return dt.date.fromisoformat(value)
    except ValueError:
        return None



def _measure_reading_boundary(session, measure_id, boundary):
    """
    Fetch either the earliest or latest reading timestamp for a given measure.

    Arguments:
      session   – requests.Session() instance
      measure_id – full measure URL or ID
      boundary  – either "earliest" or "latest"

    Returns:
      datetime.date or None if unavailable.
    """
    url = f"{measure_id}/readings.json"

    try:
        response = session.get(url, params={boundary: ""}, timeout=30)
        response.raise_for_status()
    except requests.RequestException:
        return None

    readings = response.json().get("items") or []
    if not readings:
        return None

    # Extract valid datetime objects from readings
    dates = []
    for item in readings:
        raw_time = item.get("dateTime") or item.get("date")
        parsed = _parse_timestamp(raw_time)
        if parsed:
            dates.append(parsed)

    if not dates:
        return None

    # Return the appropriate boundary
    return min(dates) if boundary == "earliest" else max(dates)


def _station_availability(session, station_id, required):
    """
    For a given station:
      - fetch all measures
      - group them by required observed property
      - for each property, find the earliest and latest reading dates (across its measures)
      - also return overall earliest/latest across all required properties

    Returns: (availability_dict, overall_earliest_iso_or_None, overall_latest_iso_or_None)
    """
    measures_url = f"{HYDROLOGY_BASE}/id/stations/{station_id}/measures.json"

    # Fetch measures (single page, up to 1000 as per original behaviour)
    try:
        resp = session.get(measures_url, params={"_limit": 1000}, timeout=30)
        resp.raise_for_status()
    except requests.RequestException:
        return {}, None, None

    measures = resp.json().get("items", []) or []

    # Prepare buckets only for required properties
    by_property = {prop: [] for prop in required}

    # Group measure IDs by observed property slug
    for m in measures:
        observed = m.get("observedProperty")
        if not isinstance(observed, dict):
            continue

        observed_id = observed.get("@id") or ""
        slug = observed_id.rsplit("/", 1)[-1] if observed_id else None
        measure_id = m.get("@id")

        if slug in by_property and measure_id:
            by_property[slug].append(measure_id)

    availability = {}
    overall_min = None  
    overall_max = None  

    # For each required property, find min/max across its measures
    for prop, measure_ids in by_property.items():
        prop_min = None  # earliest date for this property
        prop_max = None  # latest date for this property

        # dedupe measure IDs to avoid redundant boundary calls
        for measure_id in set(measure_ids):
            earliest = _measure_reading_boundary(session, measure_id, "earliest")
            latest = _measure_reading_boundary(session, measure_id, "latest")

            if earliest and latest:
                if prop_min is None or earliest < prop_min:
                    prop_min = earliest
                if prop_max is None or latest > prop_max:
                    prop_max = latest

        if prop_min and prop_max:
            availability[prop] = {
                "earliest": prop_min.isoformat(),
                "latest": prop_max.isoformat(),
            }
            # Track overall range
            if overall_min is None or prop_min < overall_min:
                overall_min = prop_min
            if overall_max is None or prop_max > overall_max:
                overall_max = prop_max
        else:
            availability[prop] = {"earliest": None, "latest": None}

    overall_earliest = overall_min.isoformat() if overall_min else None
    overall_latest = overall_max.isoformat() if overall_max else None

    return availability, overall_earliest, overall_latest


def fetch_full_water_quality_stations(
    limit_per_page=5000,
    start_date="2020-01-01",
    end_date="2025-12-31",
    required_properties=WATER_QUALITY_PROPERTIES,
):
    """
    Return monitoring stations that:
      - publish every determinand listed in required_properties
      - were operating at any point within the given date range
      - are not closed

    Each station is enriched with availability data (earliest/latest measurements).
    """

    # Validate input dates
    try:
        start = dt.date.fromisoformat(start_date)
        end = dt.date.fromisoformat(end_date)
    except ValueError as e:
        raise ValueError("start_date and end_date must be in YYYY-MM-DD format") from e

    if start > end:
        raise ValueError("start_date cannot be after end_date")

    # Setup
    required = set(required_properties)
    seen_ids = set()
    stations_list = []
    offset = 0

    # Build shared query parameters
    static_params = [
        ("_limit", limit_per_page),
        ("_projection", "notation,label,observedProperty,dateOpened,dateClosed,status"),
    ]
    property_params = [("observedProperty", p) for p in sorted(required)]

    # Fetch pages until none remain
    with requests.Session() as session:
        while True:
            params = static_params + property_params + [("_offset", offset)]

            try:
                response = session.get(STATION_BASE, params=params, timeout=30)
                response.raise_for_status()
            except requests.HTTPError as e:
                # Stop gracefully if rate-limited or forbidden
                if e.response is not None and e.response.status_code in (403, 429):
                    break
                raise

            items = response.json().get("items", [])
            if not items:
                break

            for station in items:
                # Check 1: required determinands 
                observed = {
                    p.get("@id", "").rsplit("/", 1)[-1]
                    for p in (station.get("observedProperty") or [])
                    if isinstance(p, dict)
                }
                if not required.issubset(observed):
                    continue

                # Check 2: operating dates overlap
                opened = _parse_date(station.get("dateOpened"))
                closed = _parse_date(station.get("dateClosed"))
                if not _intervals_overlap(opened, closed, start, end):
                    continue

                # Check 3: ensure not closed
                statuses = station.get("status") or []
                closed_flag = any(
                    isinstance(s, dict) and s.get("@id", "").endswith("statusClosed")
                    for s in statuses
                )
                if closed and closed < dt.date.today():
                    closed_flag = True
                if closed_flag:
                    continue

                # Avoid duplicates
                station_id = station.get("notation") or station.get("@id")
                if not station_id or station_id in seen_ids:
                    continue

                #Fetch availability info
                availability, earliest, latest = _station_availability(
                    session, station_id, required
                )

                #Add to results
                stations_list.append(
                    {
                        "id": station_id,
                        "label": station.get("label"),
                        "observed_properties": sorted(observed),
                        "dateOpened": station.get("dateOpened"),
                        "dateClosed": station.get("dateClosed"),
                        "availability": availability,
                        "overallEarliest": earliest,
                        "overallLatest": latest,
                    }
                )
                seen_ids.add(station_id)

            offset += limit_per_page

    return stations_list
