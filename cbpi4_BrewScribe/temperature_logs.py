"""Read existing CraftBeerPi log segments without running another logger."""

from __future__ import annotations

import csv
import hashlib
import math
import os
import re
from pathlib import Path

TEMPERATURE_COLUMNS = (
    "sensor_id", "label", "unit", "source_file", "source_order",
    "raw_timestamp", "raw_value", "temperature", "time_quality",
)


def csv_text(value) -> str:
    text = str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + text
    return text


def file_id(stat) -> str:
    if not stat.st_ino:
        raise OSError("The source filesystem does not provide stable file identities")
    return f"{stat.st_dev}:{stat.st_ino}"


class SourceLogError(OSError):
    pass


def _segment_lines(path, segment, original):
    try:
        with path.open("rb") as source:
            if file_id(os.fstat(source.fileno())) != segment["file_id"]:
                raise SourceLogError("The source segment changed during archive creation")
            closing_prefix = source.read(segment["prefix_length"])
            if hashlib.sha256(closing_prefix).hexdigest() != segment["prefix_sha256"]:
                raise SourceLogError("The source segment changed after its closing boundary")
            source.seek(0)
            offset = 0 if original is None else original["size"]
            if original is not None:
                prefix = source.read(original["prefix_length"])
                if (
                    segment["size"] < offset
                    or hashlib.sha256(prefix).hexdigest() != original["prefix_sha256"]
                ):
                    yield "warning", "The log was truncated or rewritten; the retained interval is incomplete."
                    offset = 0
            source.seek(offset)
            remaining = segment["size"] - offset
            while remaining > 0:
                raw = source.readline(remaining)
                if not raw:
                    yield "warning", "A segment ended before its closing boundary."
                    break
                remaining -= len(raw)
                yield "record", raw
    except OSError as error:
        raise SourceLogError("A retained source segment could not be read") from error


def clock_move(value):
    """Seconds in a CraftBeerPi clock-move marker, not a temperature measurement."""
    match = re.fullmatch(r"clock moved\s+([+-]?\d+(?:\.\d+)?)", str(value).strip())
    if match is None:
        return None
    seconds = float(match[1])
    return seconds if math.isfinite(seconds) else None


class TemperatureLogs:
    def __init__(self, directory: Path, sensors: list[dict]):
        self.directory = Path(directory)
        self.sensors = []
        seen = set()
        for sensor in sensors:
            sensor_id = sensor.get("sensor_id")
            if not isinstance(sensor_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sensor_id):
                raise ValueError("Selected sensor IDs must contain only letters, digits, hyphens, or underscores")
            if sensor_id in seen:
                raise ValueError("A temperature series was selected more than once")
            seen.add(sensor_id)
            unit = sensor.get("unit", "unknown")
            if unit not in {"c", "f", "unknown"}:
                raise ValueError("Temperature log unit must be c, f, or unknown")
            self.sensors.append({
                "sensor_id": sensor_id, "label": str(sensor.get("label", sensor_id)), "unit": unit,
            })

    def _paths(self, sensor_id):
        prefix = f"sensor_{sensor_id}.log"
        result = []
        for path in self.directory.iterdir():
            suffix = path.name[len(prefix):] if path.name.startswith(prefix) else None
            if suffix == "":
                order = 0
            elif suffix is not None and re.fullmatch(r"\.[1-9][0-9]*", suffix):
                order = int(suffix[1:])
            else:
                continue
            if path.is_file() and not path.is_symlink():
                result.append((order, path))
        return [path for _, path in sorted(result, reverse=True)]

    def capture_boundary(self) -> dict:
        result = {
            "configured": True, "source_directory": str(self.directory.resolve()),
            "series": [], "warnings": [],
        }
        for selected in self.sensors:
            series = {**selected, "files": []}
            result["series"].append(series)
            try:
                paths = self._paths(selected["sensor_id"])
                for path in paths:
                    with path.open("rb") as stream:
                        stat = os.fstat(stream.fileno())
                        prefix = stream.read(min(stat.st_size, 256))
                    series["files"].append({
                        "name": path.name, "file_id": file_id(stat), "size": stat.st_size,
                        "prefix_length": len(prefix), "prefix_sha256": hashlib.sha256(prefix).hexdigest(),
                    })
            except OSError:
                result["warnings"].append(
                    f"Could not capture log boundaries for sensor {selected['sensor_id']}."
                )
        return result

    def copy_interval(self, start: dict, end: dict, destination: Path) -> dict:
        warnings = list(start.get("warnings", [])) + list(end.get("warnings", []))
        rows = points = 0
        incomplete = bool(warnings)
        with destination.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=TEMPERATURE_COLUMNS)
            writer.writeheader()
            final_series = {series["sensor_id"]: series for series in end["series"]}
            for initial in start["series"]:
                sensor_id = initial["sensor_id"]
                final = final_series.get(sensor_id)
                if final is None:
                    warnings.append(f"Sensor {sensor_id} has no closing log boundary.")
                    incomplete = True
                    continue
                initial_files = {item["file_id"]: item for item in initial["files"]}
                final_ids = {item["file_id"] for item in final["files"]}
                active = next(
                    (item for item in initial["files"] if item["name"] == f"sensor_{sensor_id}.log"), None
                )
                if active is not None and active["file_id"] not in final_ids:
                    warnings.append(
                        f"Sensor {sensor_id}'s starting segment is no longer retained; some batch data may be missing."
                    )
                    incomplete = True
                if not initial["files"]:
                    warnings.append(
                        f"Sensor {sensor_id} had no starting log segment; retention of the full interval cannot be verified."
                    )
                    incomplete = True
                order = invalid = 0
                try:
                    current_paths = self._paths(sensor_id)
                    current_files = {}
                    for path in current_paths:
                        current_files[file_id(path.stat())] = path
                except OSError:
                    current_files = {}
                    warnings.append(f"Sensor {sensor_id}'s log files could not be read.")
                    incomplete = True
                for segment in final["files"]:
                    original = initial_files.get(segment["file_id"])
                    path = current_files.get(segment["file_id"])
                    if path is None:
                        if original is not None and original["size"] == segment["size"]:
                            continue
                        warnings.append(f"A closing segment for sensor {sensor_id} is no longer available.")
                        incomplete = True
                        continue
                    try:
                        for item_kind, value in _segment_lines(path, segment, original):
                            if item_kind == "warning":
                                warnings.append(f"Sensor {sensor_id}: {value}")
                                incomplete = True
                                continue
                            raw = value
                            try:
                                text = raw.decode("utf-8").rstrip("\r\n")
                            except UnicodeDecodeError:
                                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                                warnings.append(f"Sensor {sensor_id} contains invalid UTF-8 bytes, shown with replacement characters.")
                                incomplete = True
                            timestamp, separator, raw_value = text.partition(",")
                            if not separator:
                                timestamp, raw_value = "", text
                            complete = raw.endswith(b"\n")
                            number = ""
                            try:
                                parsed = float(raw_value)
                                if math.isfinite(parsed) and separator and complete:
                                    number = parsed
                            except ValueError:
                                pass
                            if number == "" and clock_move(raw_value) is None:
                                invalid += 1
                            elif number != "":
                                points += 1
                            if not complete:
                                warnings.append(f"Sensor {sensor_id} has a partial record at the closing boundary.")
                                incomplete = True
                            order += 1
                            rows += 1
                            writer.writerow({
                                "sensor_id": csv_text(sensor_id),
                                "label": csv_text(initial["label"]),
                                "unit": initial["unit"],
                                "source_file": csv_text(segment["name"]),
                                "source_order": order,
                                "raw_timestamp": csv_text(timestamp),
                                "raw_value": csv_text(raw_value),
                                "temperature": number,
                                "time_quality": "source_timestamp_unverified",
                            })
                    except SourceLogError:
                        warnings.append(f"A retained segment for sensor {sensor_id} could not be archived.")
                        incomplete = True
                if invalid:
                    warnings.append(
                        f"Sensor {sensor_id} contains {invalid} invalid temperature records; their raw text is retained."
                    )
                    incomplete = True
        if not start["series"]:
            status = "not_configured"
            warnings.append("No temperature series were selected for this brew day.")
        elif not rows:
            status = "unavailable"
            warnings.append("No temperature records were available inside the captured boundaries.")
        else:
            status = "partial" if incomplete else "complete"
        warnings.append(
            "Temperature timestamps are retained as logged, without an assumed time zone or clock correction; source_order preserves file order."
        )
        warnings.append(
            "The temperature interval uses server-captured start and close boundaries. An offline or backdated start does not recover earlier temperature readings."
        )
        warnings.append(
            "Only records already written to CraftBeerPi's retained log files can be copied. Buffered readings lost during power loss cannot be recovered."
        )
        return {
            "temperature_status": status, "row_count": rows, "point_count": points,
            "warnings": list(dict.fromkeys(warnings)),
            "series": [
                {key: series[key] for key in ("sensor_id", "label", "unit")}
                for series in start["series"]
            ],
        }
