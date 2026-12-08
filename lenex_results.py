"""Read and order individual swimming results without comparing display strings."""

import re
import warnings
import xml.etree.ElementTree as ET
from collections import defaultdict


def parse_swim_time(value):
    """Return integer hundredths, or None for missing/zero/invalid times.

    LENEX uses HH:MM:SS.ss and NT. Also accept the older scripts' MM:SS.ss
    input. A zero time is treated as a placeholder, never as a winning swim.
    """
    value = value.strip()
    parts = value.split(":")
    if len(parts) not in (2, 3):
        return None
    if not all(re.fullmatch(r"[0-9]+", part) for part in parts[:-1]):
        return None
    if not re.fullmatch(r"[0-9]{2}\.[0-9]{2}", parts[-1]):
        return None
    seconds, hundredths = map(int, parts[-1].split("."))
    minutes = int(parts[-2])
    hours = int(parts[0]) if len(parts) == 3 else 0
    if seconds >= 60 or (len(parts) == 3 and (minutes >= 60 or hours > 99)):
        return None
    total = ((hours * 60 + minutes) * 60 + seconds) * 100 + hundredths
    return total or None


def format_swim_time(hundredths, wiki=False):
    """Format a valid numeric time independently of its sorting key."""
    minutes, remainder = divmod(hundredths, 6000)
    seconds, fraction = divmod(remainder, 100)
    if wiki:
        suffix = f'{seconds:02d}"{fraction:02d}'
        return f"{minutes}'{suffix}" if minutes else suffix
    return f"{minutes}:{seconds:02d}.{fraction:02d}"


def read_results(filename, event_data, wiki=False):
    """Return one result list per event, including unranked/status-only rows.

    Regular, valid swims receive competition ranks (1, 2, 2, 4). Exhibition
    swims follow ranked results; other statuses and invalid times follow in
    source order. Neither group receives a position.
    """
    try:
        root = ET.parse(filename).getroot()
    except (OSError, ET.ParseError) as error:
        print(f"Error reading Lenex file '{filename}': {error}")
        return []

    heat_numbers = {}
    for event in root.findall(".//EVENT"):
        event_id = event.get("eventid", "")
        for heat in event.findall("./HEATS/HEAT"):
            heat_numbers[event_id, heat.get("heatid", "")] = heat.get("number", "")

    by_event = defaultdict(list)
    for club in root.findall(".//CLUB"):
        nationality = club.get("nation", "")
        for athlete in club.findall(".//ATHLETE"):
            full_name = " ".join(filter(None, (
                athlete.get("firstname", ""), athlete.get("lastname", "").title()
            )))
            for result in athlete.findall("./RESULTS/RESULT"):
                event_id = result.get("eventid", "")
                raw_time = result.get("swimtime", "").strip()
                status = result.get("status", "").strip().upper()
                numeric_time = parse_swim_time(raw_time)
                if numeric_time is None and raw_time not in ("", "NT", "00:00:00.00"):
                    warnings.warn(
                        f"Event {event_id}, {full_name}: invalid or zero swim time "
                        f"{raw_time!r}; retaining the result without a position.",
                        RuntimeWarning,
                        stacklevel=2,
                    )
                # Legacy Omega exports may supply heat directly. Standard LENEX
                # instead references a HEAT element; an ID is not a heat number.
                heat = result.get("heat", "") or heat_numbers.get(
                    (event_id, result.get("heatid", "")), ""
                )
                by_event[event_id].append({
                    "name": full_name,
                    "nationality": nationality,
                    "time": (format_swim_time(numeric_time, wiki)
                             if numeric_time is not None else raw_time or "NT"),
                    "lane": result.get("lane", ""),
                    "heat": heat,
                    "status": status,
                    "position": None,
                    "_hundredths": numeric_time,
                })

    all_results = []
    for event in event_data:
        results = by_event.get(event["id_event"], [])

        def sort_key(result):
            timed = result["_hundredths"] is not None
            if timed and not result["status"]:
                return (0, result["_hundredths"])
            if timed and result["status"] == "EXH":
                return (1, result["_hundredths"])
            return (2, 0)

        results.sort(key=sort_key)
        ranked_count = 0
        previous_time = None
        position = None
        for result in results:
            numeric_time = result.pop("_hundredths")
            if numeric_time is not None and not result["status"]:
                ranked_count += 1
                if numeric_time != previous_time:
                    position = ranked_count
                result["position"] = position
                previous_time = numeric_time
        all_results.append(results)
    return all_results
