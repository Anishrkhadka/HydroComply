"""Lightweight helpers for discovering hydrology monitoring stations."""

# from __future__ import annotations
import datetime as dt
import requests

from src.config import HYDROLOGY_BASE, STATION_BASE, WATER_QUALITY_PROPERTIES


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
            cleaned = value.replace("Z", "+00:00")
            return dt.datetime.fromisoformat(cleaned).date()
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def _intervals_overlap(opened,closed,start,end):
    opened = opened or dt.date.min
    closed = closed or dt.date.max
    return not (closed < start or opened > end)


def _measure_reading_boundary(session,measure_id,boundary):
    url = f"{measure_id}/readings.json"
    try:
        response = session.get(url, params={boundary: ""}, timeout=30)
        response.raise_for_status()
    except requests.RequestException:
        return None

    items = response.json().get("items", [])
    if not items:
        return None

    dates = [
        _parse_timestamp(item.get("dateTime") or item.get("date"))
        for item in items
    ]
    dates = [d for d in dates if d]
    if not dates:
        return None

    return min(dates) if boundary == "earliest" else max(dates)


def _station_availability(session,station_id,required):

    measures_url = f"{HYDROLOGY_BASE}/id/stations/{station_id}/measures.json"
    try:
        response = session.get(measures_url, params={"_limit": 1000}, timeout=30)
        response.raise_for_status()
    except requests.RequestException:
        return {}, None, None

    measures = response.json().get("items", [])
    by_property = {prop: [] for prop in required}

    for measure in measures:
        observed = measure.get("observedProperty")
        if not isinstance(observed, dict):
            continue
        observed_id = observed.get("@id")
        if not observed_id:
            continue
        slug = observed_id.rsplit("/", 1)[-1]
        if slug in by_property and measure.get("@id"):
            by_property[slug].append(measure["@id"])

    availability = {}
    prop_earliest= []
    prop_latest = []

    for prop, measure_ids in by_property.items():
        earliest_dates= []
        latest_dates= []
        for measure_id in measure_ids:
            earliest = _measure_reading_boundary(session, measure_id, "earliest")
            latest = _measure_reading_boundary(session, measure_id, "latest")
            if earliest and latest:
                earliest_dates.append(earliest)
                latest_dates.append(latest)

        if earliest_dates and latest_dates:
            prop_earliest.append(min(earliest_dates))
            prop_latest.append(max(latest_dates))
            availability[prop] = {
                "earliest": min(earliest_dates).isoformat(),
                "latest": max(latest_dates).isoformat(),
            }
        else:
            availability[prop] = {
                "earliest": None,
                "latest": None,
            }

    overall_earliest = min(prop_earliest).isoformat() if prop_earliest else None
    overall_latest = max(prop_latest).isoformat() if prop_latest else None

    return availability, overall_earliest, overall_latest


def fetch_full_water_quality_stations(
    limit_per_page= 5000,
    start_date= "2020-01-01",
    end_date= "2025-12-31",
    required_properties= WATER_QUALITY_PROPERTIES):
    """
    Return monitoring stations that publish every determinand in `required_properties`
    and whose published operating window overlaps the supplied date range.

    Each station entry is enriched with observed data availability inferred from the
    API's earliest/latest measure endpoints (per determinand and overall).
    """
    try:
        start = dt.date.fromisoformat(start_date)
        end = dt.date.fromisoformat(end_date)
    except ValueError as exc:
        raise ValueError("start_date and end_date must be YYYY-MM-DD") from exc
    if start > end:
        raise ValueError("start_date is after end_date")

    required = set(required_properties)
    seen = set()
    results = []
    offset = 0

    with requests.Session() as session:
        required_params = [("observedProperty", prop) for prop in sorted(required)]

        while True:
            params = [
                ("_limit", limit_per_page),
                ("_offset", offset),
                ("_projection", "notation,label,observedProperty,dateOpened,dateClosed,status"),
            ] + required_params

            try:
                response = session.get(STATION_BASE, params=params, timeout=30)
                response.raise_for_status()
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code in (403, 429):
                    break
                raise

            stations = response.json().get("items", [])
            if not stations:
                break

            for station in stations:
                observed = {
                    prop.get("@id", "").rsplit("/", 1)[-1]
                    for prop in station.get("observedProperty", [])
                    if isinstance(prop, dict)
                }
                if not required.issubset(observed):
                    continue

                opened = _parse_date(station.get("dateOpened"))
                closed = _parse_date(station.get("dateClosed"))
                if not _intervals_overlap(opened, closed, start, end):
                    continue

                statuses = station.get("status") or []
                is_closed = any(
                    isinstance(status, dict)
                    and status.get("@id", "").endswith("statusClosed")
                    for status in statuses
                )
                if closed and closed < dt.date.today():
                    is_closed = True
                if is_closed:
                    continue

                station_id = station.get("notation") or station.get("@id")
                if not station_id or station_id in seen:
                    continue

                availability, overall_earliest, overall_latest = _station_availability(
                    session,
                    station_id,
                    required,
                )

                results.append(
                    {
                        "id": station_id,
                        "label": station.get("label"),
                        "observed_properties": sorted(observed),
                        "dateOpened": station.get("dateOpened"),
                        "dateClosed": station.get("dateClosed"),
                        "availability": availability,
                        "overallEarliest": overall_earliest,
                        "overallLatest": overall_latest,
                    }
                )
                seen.add(station_id)

            offset += limit_per_page

    return results

