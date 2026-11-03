"""Offline plots of an archived CSV, with no wall-clock reconstruction."""

from __future__ import annotations

import csv
import html
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .temperature_logs import TEMPERATURE_COLUMNS, csv_text


DETAIL_LIMIT = 240
DISPLAY_BUCKETS = 240
LEFT, RIGHT, TOP, BOTTOM = 112, 936, 28, 288

GRAPH_STYLES = """
.temperature-series{border:1px solid #d5dbe3;border-radius:12px;padding:1rem;margin:1.5rem 0}
.temperature-series h3{margin-top:0;overflow-wrap:anywhere}
.temperature-scroll{overflow-x:auto}
.temperature-svg{display:block;width:100%;min-width:60rem;height:auto;color:#263445}
.temperature-svg text{font:13px system-ui,sans-serif;fill:currentColor}
.temperature-grid{stroke:#dbe1e8;stroke-width:1}
.temperature-axis{stroke:#687585;stroke-width:1}
.temperature-line{fill:none;stroke:#175ba4;stroke-width:2}
.temperature-point{fill:#175ba4;stroke:white;stroke-width:1}
.temperature-range{fill:none;stroke:#175ba4;stroke-width:2}
.temperature-gap{fill:none;stroke:#a32929;stroke-width:2}
.temperature-notice{background:#f0f4f9;border-left:4px solid #175ba4;padding:.75rem}
.temperature-unavailable{font-weight:600}
.temperature-series details{margin-top:1rem}
.temperature-series summary{cursor:pointer}
.temperature-series td{vertical-align:top}
.temperature-series code{white-space:pre-wrap;overflow-wrap:anywhere}
@media print{.temperature-svg{min-width:0}.temperature-scroll{overflow:visible}
.temperature-series{break-inside:avoid}}
"""


def _escape(value) -> str:
    return html.escape(str(value), quote=True)


def _number(value: float) -> str:
    return format(value, ".6g")


@dataclass
class _Sample:
    position: int
    value: Optional[float]
    row: dict[str, str]

    @property
    def source_order(self) -> Optional[int]:
        try:
            order = int(self.row["source_order"])
        except ValueError:
            return None
        return order if order > 0 else None


@dataclass
class _Series:
    sensor_id: str
    label: str
    unit: str
    samples: list[_Sample] = field(default_factory=list)


def _read_series(path: Path, manifest: dict):
    series = {}
    for selected in manifest["series"]:
        if (
            not isinstance(selected, dict)
            or any(not isinstance(selected.get(key), str) for key in ("sensor_id", "label", "unit"))
        ):
            raise ValueError("Invalid temperature series metadata")
        sensor_id = csv_text(selected["sensor_id"])
        key = (sensor_id, selected["unit"])
        series[key] = _Series(sensor_id, selected["label"], selected["unit"])
    sensor_rows = Counter()
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        if reader.fieldnames != list(TEMPERATURE_COLUMNS):
            raise ValueError("Invalid archived temperature CSV header")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Incomplete archived temperature CSV row")
            sensor_id, unit = row["sensor_id"], row["unit"]
            key = (sensor_id, unit)
            if key not in series:
                series[key] = _Series(sensor_id, row["label"] or sensor_id, unit)
            sensor_rows[sensor_id] += 1
            try:
                value = float(row["temperature"])
                if not math.isfinite(value):
                    value = None
            except ValueError:
                value = None
            series[key].samples.append(_Sample(sensor_rows[sensor_id], value, row))
    return list(series.values()), sensor_rows


def _continues(previous: _Sample, current: _Sample) -> bool:
    order = previous.source_order
    return (
        previous.position + 1 == current.position
        and previous.row["source_file"] == current.row["source_file"]
        and order is not None
        and current.source_order == order + 1
    )


def _unit(unit: str) -> tuple[str, str]:
    if unit == "c":
        return "°C", "Temperature (°C)"
    if unit == "f":
        return "°F", "Temperature (°F)"
    if unit == "unknown":
        return "unit unknown (no conversion assumed)", "Temperature (unit unknown)"
    if not unit:
        return "unit not declared (no conversion assumed)", "Temperature (unit not declared)"
    return f"unrecognized declared unit: {unit} (no conversion assumed)", "Temperature (unrecognized unit)"


def _sample_title(sample: _Sample) -> str:
    row = sample.row
    value = "not plotted: invalid or missing numeric reading" if sample.value is None else _number(sample.value)
    return (
        f"Sample {sample.position}; temperature: {value}\n"
        f"Sensor: {row['sensor_id']}; label: {row['label']}; declared unit: {row['unit']}\n"
        f"Raw timestamp: {row['raw_timestamp']}\n"
        f"Raw value: {row['raw_value']}\n"
        f"Source file: {row['source_file']}; source_order: {row['source_order']}\n"
        f"Time quality: {row['time_quality']}"
    )


def _gap(x: float, title: str) -> str:
    return (
        f'<path class="temperature-gap" d="M {x - 3:.3f} 295 L {x + 3:.3f} 301 '
        f'M {x - 3:.3f} 301 L {x + 3:.3f} 295">'
        f"<title>{_escape(title)}</title></path>"
    )


def _details(samples: list[_Sample]) -> str:
    if not samples or len(samples) > DETAIL_LIMIT:
        return ""
    rows = []
    for sample in samples:
        row = sample.row
        value = "Invalid / missing — not plotted" if sample.value is None else row["temperature"]
        rows.append(
            "<tr>" + "".join(f"<td><code>{_escape(value)}</code></td>" for value in (
                sample.position, row["source_order"], row["raw_timestamp"], row["raw_value"],
                value, row["source_file"], row["time_quality"],
            )) + "</tr>"
        )
    return (
        "<details><summary>Archived sample details (raw timestamps, not corrected)</summary>"
        '<div class="temperature-scroll"><table><thead><tr>'
        "<th>Sample</th><th>source_order</th><th>Raw timestamp</th><th>Raw value</th>"
        "<th>Numeric temperature</th><th>Source file</th><th>Time quality</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div></details>"
    )


def _chart(series: _Series, total_rows: int, chart_id: str) -> tuple[str, str]:
    samples = series.samples
    values = [sample.value for sample in samples if sample.value is not None]
    low, high = min(values), max(values)
    # Normalize before subtracting: two finite extremes can have an infinite difference.
    scale = max(abs(low), abs(high)) or 1.0
    scaled_low, scaled_high = low / scale, high / scale
    span = scaled_high - scaled_low

    def x(position):
        return (LEFT + RIGHT) / 2 if total_rows == 1 else (
            LEFT + (position - 1) / (total_rows - 1) * (RIGHT - LEFT)
        )

    def y(value):
        return (TOP + BOTTOM) / 2 if not span else (
            BOTTOM - (value / scale - scaled_low) / span * (BOTTOM - TOP)
        )

    unit_label, axis_title = _unit(series.unit)
    svg = [
        f'<svg class="temperature-svg" xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 960 360" fill="none" role="img" aria-labelledby="{chart_id}-title {chart_id}-description">',
        f'<title id="{chart_id}-title">{_escape(series.label)} — {_escape(unit_label)}</title>',
        f'<desc id="{chart_id}-description">Temperature by per-sensor archived sample order, '
        "NOT elapsed time. Raw timestamps are unverified. Independent sensor axes do not "
        "establish time alignment. Invalid readings are not interpolated.</desc>",
        f'<text x="{LEFT}" y="17">{_escape(axis_title)}</text>',
    ]
    ticks = [(0.5, low)] if not span else [
        (fraction, low if fraction == 0 else high if fraction == 1 else
         (scaled_low * (1 - fraction) + scaled_high * fraction) * scale)
        for fraction in (0, 0.25, 0.5, 0.75, 1)
    ]
    for fraction, value in ticks:
        vertical = BOTTOM - fraction * (BOTTOM - TOP)
        svg.append(
            f'<path class="temperature-grid" d="M {LEFT} {vertical:.3f} H {RIGHT}"/>'
            f'<text x="{LEFT - 10}" y="{vertical + 4:.3f}" text-anchor="end">{_number(value)}</text>'
        )
    svg.append(f'<path class="temperature-axis" d="M {LEFT} {TOP} V {BOTTOM} H {RIGHT}"/>')
    for position in sorted({1, (total_rows + 1) // 2, total_rows}):
        svg.append(
            f'<text x="{x(position):.3f}" y="322" text-anchor="middle">{position}</text>'
        )
    svg.append(
        f'<text x="{(LEFT + RIGHT) / 2:.3f}" y="349" text-anchor="middle">'
        "Sample order — NOT elapsed time</text>"
    )
    if len(samples) <= DETAIL_LIMIT:
        path, points, gaps = [], [], []
        previous = None
        segments = boundaries = 0
        for sample in samples:
            horizontal = x(sample.position)
            if sample.value is None:
                gaps.append(_gap(horizontal, _sample_title(sample)))
                previous = None
                continue
            continues = previous is not None and _continues(previous, sample)
            if not continues:
                segments += 1
                if previous is not None:
                    boundaries += 1
            path.append(f'{"L" if continues else "M"} {horizontal:.3f} {y(sample.value):.3f}')
            points.append(
                f'<circle class="temperature-point" cx="{horizontal:.3f}" '
                f'cy="{y(sample.value):.3f}" r="3.5">'
                f"<title>{_escape(_sample_title(sample))}</title></circle>"
            )
            previous = sample
        svg.append(
            f'<path class="temperature-line" data-segment-count="{segments}" '
            f'd="{" ".join(path)}"/>'
        )
        svg.extend(points)
        svg.extend(gaps)
        explanation = (
            "Dots show every finite numeric reading. Lines join only adjacent valid rows "
            "in the same source file, unit, and consecutive source_order. "
            "Red crosses below the plot mark invalid/missing readings."
        )
        if boundaries:
            explanation += (
                f" {boundaries} source-file, source-order, or unit boundary/boundaries also "
                "interrupt the line; their duration is unknown."
            )
    else:
        buckets = {}
        for sample in samples:
            bucket = (sample.position - 1) * DISPLAY_BUCKETS // total_rows
            buckets.setdefault(bucket, []).append(sample)
        gap_buckets = 0
        for bucket, members in buckets.items():
            numeric = [sample.value for sample in members if sample.value is not None]
            invalid = len(members) - len(numeric)
            discontinuities = sum(
                not _continues(previous, current)
                for previous, current in zip(members, members[1:])
            )
            horizontal = x(1 + (bucket + 0.5) * total_rows / DISPLAY_BUCKETS)
            horizontal = max(LEFT, min(RIGHT, horizontal))
            title = (
                f"Samples {members[0].position}–{members[-1].position}; "
                f"{len(numeric)} finite readings; {invalid} invalid/missing rows; "
                f"{discontinuities} source/order/unit discontinuities within this bucket.\n"
                f"First raw timestamp: {members[0].row['raw_timestamp']}\n"
                f"Last raw timestamp: {members[-1].row['raw_timestamp']}\n"
                "Individual timestamps and values remain in temperatures.csv."
            )
            if numeric:
                minimum, maximum = min(numeric), max(numeric)
                upper, lower = y(maximum), y(minimum)
                title += f"\nMinimum: {_number(minimum)}; maximum: {_number(maximum)}"
                svg.append(
                    f'<path class="temperature-range" data-row-count="{len(members)}" '
                    f'data-point-count="{len(numeric)}" data-min="{minimum}" data-max="{maximum}" '
                    f'd="M {horizontal - 1:.3f} {upper:.3f} H {horizontal + 1:.3f} '
                    f'M {horizontal:.3f} {upper:.3f} V {lower:.3f} '
                    f'M {horizontal - 1:.3f} {lower:.3f} H {horizontal + 1:.3f}">'
                    f"<title>{_escape(title)}</title></path>"
                )
            if invalid or discontinuities:
                gap_buckets += 1
                svg.append(_gap(horizontal, title))
        explanation = (
            f"Display reduction: all {len(samples)} archived rows for this sensor/unit are represented "
            f"in {len(buckets)} sample-order buckets. Every finite reading contributes to its "
            "bucket's minimum/maximum range (blue marks), not an interpolated curve. "
            "No line joins buckets. Within-bucket order and individual gaps are not drawn. "
            f"{gap_buckets} bucket(s) with invalid/missing rows or source/order/unit discontinuities "
            "are marked with red crosses. Full-resolution readings and raw timestamps remain "
            "in temperatures.csv; no archived rows were removed."
        )
    svg.append("</svg>")
    return '<div class="temperature-scroll">' + "".join(svg) + "</div>", explanation


def render_temperature_graphs(path: Path, manifest: dict) -> str:
    """Read only the frozen archive; malformed numeric cells become explicit gaps."""
    series, sensor_rows = _read_series(path, manifest)
    parts = [
        '<section aria-labelledby="temperature-graphs-heading">'
        '<h2 id="temperature-graphs-heading">Archived temperature graphs</h2>',
        '<p class="temperature-notice">These are existing CraftBeerPi log readings copied at Close, '
        "not a second logger. The x-axis counts retained CSV rows within each sensor, including "
        "invalid rows; it is <strong>NOT elapsed time</strong>. Raw timestamps are retained without "
        "clock repair, time-zone assumptions, or an inferred outage duration. "
        "Separate sensors have independent sample axes: do not align them in time. "
        "Different declared units are shown separately, without conversion.</p>",
        "<p>Missing or rotated-away source ranges may have unknown positions and sizes on these "
        "axes. Even a joined line does not prove uninterrupted recording. See the archive warnings "
        'above. <a href="temperatures.csv">Full archived temperature CSV</a> includes raw timestamps, '
        "values, source_order, and time-quality flags. Tooltip/details text preserves the CSV's "
        "spreadsheet-safety apostrophes where present.</p>",
    ]
    if not series:
        status = {
            "not_configured": "No temperature source was set up",
            "complete": "The archive is complete",
            "partial": "Only part of the temperature archive is available",
            "unavailable": "The temperature archive is unavailable",
            "recovered_unverified": "The archive was recovered; its completeness is unverified",
        }.get(manifest["temperature_status"], "The temperature archive status is unknown")
        parts.append(
            '<p class="temperature-unavailable">No temperature graph available: '
            f'{_escape(status)}; no archived series or readings. '
            "No temperatures have been invented.</p>"
        )
    for index, item in enumerate(series):
        numeric = sum(sample.value is not None for sample in item.samples)
        invalid = len(item.samples) - numeric
        unit_label, _ = _unit(item.unit)
        parts.append(
            f'<article class="temperature-series" data-sensor-id="{_escape(item.sensor_id)}" '
            f'data-unit="{_escape(item.unit)}" data-row-count="{len(item.samples)}" '
            f'data-point-count="{numeric}" data-invalid-count="{invalid}">'
            f"<h3>{_escape(item.label)} — {_escape(unit_label)}</h3>"
            f"<p>Sensor: {_escape(item.sensor_id)}. {len(item.samples)} archived rows; "
            f"{numeric} finite numeric readings; {invalid} invalid/missing readings (gaps).</p>"
        )
        if numeric:
            svg, explanation = _chart(item, sensor_rows[item.sensor_id], f"temperature-chart-{index}")
            parts.extend((svg, f"<p>{_escape(explanation)}</p>"))
        else:
            parts.append(
                '<p class="temperature-unavailable">No graph available: '
                + ("all archived readings are invalid or missing." if item.samples else
                   "no archived readings for this selected sensor/unit.")
                + " See the record limits and warnings; no curve has been fabricated.</p>"
            )
            if len(item.samples) > DETAIL_LIMIT:
                parts.append("<p>All raw invalid/missing records remain in temperatures.csv.</p>")
        parts.extend((_details(item.samples), "</article>"))
    parts.append("</section>")
    return "".join(parts)
