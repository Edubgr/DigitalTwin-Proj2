"""Offline analysis of passive sequential/concurrent runs; no robot connection."""

import argparse
import bisect
import csv
import gzip
import hashlib
import html
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing import distribution, summarize_cycles


def svg_chart(title, series, x_label, y_label):
    colors = {"sequential": "#1769aa", "concurrent": "#d65f00"}
    all_points = [point for points in series.values() for point in points]
    x_min, x_max = min(x for x, y in all_points), max(x for x, y in all_points)
    y_max = max(y for x, y in all_points) * 1.15 or 1

    def x_pos(value):
        return 70 + (value - x_min) / (x_max - x_min or 1) * 630

    def y_pos(value):
        return 260 - value / y_max * 210

    parts = [
        f'<section><h2>{html.escape(title)}</h2><svg viewBox="0 0 760 320" role="img"><title>{html.escape(title)}</title>'
    ]
    for tick in range(5):
        y = tick / 4 * y_max
        parts.append(
            f'<path d="M70 {y_pos(y):.2f}H700" stroke="#ddd"/><text x="62" y="{y_pos(y) + 4:.2f}" text-anchor="end">{y:.2f}</text>'
        )
    for tick in range(5):
        x = x_min + tick / 4 * (x_max - x_min)
        parts.append(f'<text x="{x_pos(x):.2f}" y="282" text-anchor="middle">{x:g}</text>')
    for mode, points in series.items():
        coords = " ".join(f"{x_pos(x):.2f},{y_pos(y):.2f}" for x, y in points)
        parts.append(
            f'<polyline points="{coords}" fill="none" stroke="{colors[mode]}" stroke-width="2"/>'
        )
        if len(points) <= 10:
            for x, y in points:
                parts.append(
                    f'<circle cx="{x_pos(x):.2f}" cy="{y_pos(y):.2f}" r="4" fill="{colors[mode]}"><title>{mode}, {x_label} {x:g}: {y:.4f} {y_label}</title></circle>'
                )
    parts.append(
        f'<text x="385" y="308" text-anchor="middle">{html.escape(x_label)}</text><text x="70" y="24">{html.escape(y_label)}</text></svg></section>'
    )
    return "".join(parts)


def write_charts(folder, runs, pooled):
    charts = []
    for title, ylabel, getter in (
        (
            "Deadline misses by pair",
            "% of completed cycles",
            lambda row: row["timing"]["deadline_miss_fraction"] * 100,
        ),
        (
            "Aggregate CPU by pair",
            "% of one core (backend + descendants)",
            lambda row: row["resources"]["aggregate_cpu_percent_one_core_mean"],
        ),
        (
            "Proportional memory by pair",
            "Median PSS (MiB)",
            lambda row: (
                row["resources"]["pss_sum_mib"]["median"]
                if row["resources"]["pss_sum_mib"]
                else None
            ),
        ),
    ):
        series = {
            mode: [
                (row["pair"], getter(row))
                for row in sorted(runs, key=lambda r: r["pair"])
                if row["architecture"] == mode and getter(row) is not None
            ]
            for mode in ("sequential", "concurrent")
        }
        if all(series.values()):
            charts.append(svg_chart(title, series, "Pair", ylabel))
    tails = {}
    for mode, rows in pooled.items():
        values = sorted(row["release_jitter_ms"] for row in rows)
        tails[mode] = [
            (threshold / 2, 100 * (1 - bisect.bisect_right(values, threshold / 2) / len(values)))
            for threshold in range(10, 81)
        ]
    charts.append(
        svg_chart(
            "Release jitter exceedance (observed tail)",
            tails,
            "Threshold (ms)",
            "% of cycles strictly above threshold",
        )
    )
    page = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Passive A/B measurements</title><style>body{font:16px system-ui;max-width:1000px;margin:32px auto;padding:0 16px;color:#222}svg{width:100%;max-width:900px}svg text{font-size:12px}.sequential{color:#1769aa}.concurrent{color:#d65f00}section{border-top:1px solid #ddd}</style><h1>Passive sequential / concurrent comparison</h1><p><b class="sequential">Blue: sequential</b> · <b class="concurrent">Orange: concurrent</b></p><p>Idle only; five 60-second runs per mode. Pair numbers are measurement pairs, not simultaneous runs. All vertical axes start at zero. No powered-motion or statistical-superiority claim.</p>'
    (folder / "charts.html").write_text(page + "".join(charts) + "</html>", encoding="utf-8")


def resource_metrics(samples, ticks):
    cpu_seconds = elapsed = 0.0
    rates = []
    host_rates = []
    changes = 0
    for left, right in zip(samples, samples[1:]):
        dt = right["at_s"] - left["at_s"]
        if dt <= 0:
            continue
        a = {(row["pid"], row["start_ticks"]): row for row in left["processes"]}
        b = {(row["pid"], row["start_ticks"]): row for row in right["processes"]}
        if a.keys() != b.keys():
            changes += 1
        used = (
            sum(max(0, b[key]["cpu_ticks"] - a[key]["cpu_ticks"]) for key in a.keys() & b.keys())
            / ticks
        )
        cpu_seconds += used
        elapsed += dt
        rates.append(used / dt * 100)
        host_dt = right["host_cpu_ticks"] - left["host_cpu_ticks"]
        idle_dt = right["host_idle_ticks"] - left["host_idle_ticks"]
        if host_dt > 0:
            host_rates.append((1 - idle_dt / host_dt) * 100)
    return {
        "aggregate_cpu_percent_one_core_mean": cpu_seconds / elapsed * 100 if elapsed else None,
        "aggregate_cpu_percent_one_core": distribution(rates),
        "host_cpu_percent_all_cores": distribution(host_rates),
        "rss_sum_mib": distribution(row["rss_sum_bytes"] / 2**20 for row in samples),
        "pss_sum_mib": distribution(
            row["pss_sum_bytes"] / 2**20 for row in samples if row["pss_sum_bytes"] is not None
        ),
        "temperature_c": distribution(
            row["temperature_c"] for row in samples if row["temperature_c"] is not None
        ),
        "frequency_mhz": distribution(
            row["frequency_mhz"] for row in samples if row["frequency_mhz"] is not None
        ),
        "process_tree_changes": changes,
    }


def paired_deltas(runs):
    pairs = {}
    for row in runs:
        pairs.setdefault(row["pair"], {})[row["architecture"]] = row
    result = []
    for pair, modes in sorted(pairs.items()):
        if set(modes) != {"sequential", "concurrent"}:
            raise ValueError("Incomplete architecture pair")
        a, b = modes["sequential"], modes["concurrent"]
        result.append(
            {
                "pair": pair,
                "deadline_miss_rate_delta_pp": 100
                * (b["timing"]["deadline_miss_fraction"] - a["timing"]["deadline_miss_fraction"]),
                "jitter_p99_delta_ms": b["timing"]["metrics_ms"]["release_jitter_ms"]["p99"]
                - a["timing"]["metrics_ms"]["release_jitter_ms"]["p99"],
                "cpu_mean_delta_pp": b["resources"]["aggregate_cpu_percent_one_core_mean"]
                - a["resources"]["aggregate_cpu_percent_one_core_mean"],
            }
        )
    return result


def analyze(folder):
    plan = json.loads((folder / "comparison.json").read_text())
    if plan.get("status") != "completed":
        raise ValueError("Comparison did not complete; do not report it as valid")
    runs = []
    pooled = {"sequential": [], "concurrent": []}
    artifacts = {}
    software = None
    for declared in plan["runs"]:
        directory = folder / f"{declared['index']:02d}-{declared['architecture']}"
        manifest = json.loads((directory / "manifest.json").read_text())
        if manifest["status"] != "completed" or manifest["collection_gaps"]:
            raise ValueError("Invalid or incomplete run")
        if software is not None and manifest["software"] != software:
            raise ValueError("Different source/platform identities")
        software = manifest["software"]
        with gzip.open(directory / "cycles.jsonl.gz", "rt") as stream:
            rows = [json.loads(line) for line in stream]
        if not rows or any(
            row["real_running"]
            or row["simulation_running"]
            or not row["feedback_valid"]
            or row["proximity_state"] != "clear"
            for row in rows
        ):
            raise ValueError("Run violates passive conditions")
        timing = summarize_cycles(rows)
        if timing != manifest["summary"]:
            raise ValueError("Raw timing does not match manifest")
        resource_rows = json.loads((directory / "resources.json").read_text())
        metrics = resource_metrics(resource_rows, plan["clock_ticks_per_second"])
        warnings = []
        for key in ("throttled_start", "throttled_end"):
            value = manifest.get(key)
            if value is None:
                warnings.append(f"{key} unknown")
            elif value & 0xF:
                warnings.append(f"{key} indicates active throttling/undervoltage")
        if metrics["process_tree_changes"]:
            warnings.append("Process tree changed during resource sampling")
        drop_values = [
            row.get("transport_rx_dropped_chunks")
            for row in rows
            if row.get("transport_rx_dropped_chunks") is not None
        ]
        drops = max(drop_values) - min(drop_values) if drop_values else None
        result = {
            "index": manifest["index"],
            "pair": manifest["pair"],
            "architecture": manifest["architecture"],
            "timing": timing,
            "resources": metrics,
            "rx_chunk_drops_delta": drops,
            "resource_processes_initial": resource_rows[0]["processes"],
            "warnings": warnings,
        }
        runs.append(result)
        pooled[manifest["architecture"]].extend(rows)
        for path in directory.iterdir():
            if path.suffix in (".json", ".gz", ".log"):
                artifacts[str(path.relative_to(folder))] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    if len(runs) != 2 * plan["repetitions"]:
        raise ValueError("Wrong number of runs")
    summary = {
        "analysis_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "scenario": plan["scenario"],
        "software": software,
        "pooled_timing": {mode: summarize_cycles(rows) for mode, rows in pooled.items()},
        "runs": runs,
        "paired_deltas_concurrent_minus_sequential": paired_deltas(runs),
        "artifact_sha256": artifacts,
        "limitations": [
            "Idle only: no active PID actuation, Path, simulation or planning",
            "Background OS work not fully controlled; same measurement cadence is not identical overhead",
            "Execution scopes differ: sequential includes serial I/O; concurrent offloads it",
            "Only completed host cycles are counted; these are not guaranteed WCET or actuator latencies",
            "RSS sums double-count shared pages; prefer aggregate PSS",
            "Five pairs support descriptive results, not a general claim of statistical superiority",
        ],
    }
    (folder / "analysis.json").write_text(json.dumps(summary, indent=2))
    with (folder / "runs.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "index",
                "pair",
                "architecture",
                "cycles",
                "misses",
                "miss_percent",
                "jitter_p99_ms",
                "period_p99_ms",
                "cpu_mean_percent_one_core",
                "pss_median_mib",
            ]
        )
        for row in runs:
            pss = row["resources"]["pss_sum_mib"]
            writer.writerow(
                [
                    row["index"],
                    row["pair"],
                    row["architecture"],
                    row["timing"]["samples"],
                    row["timing"]["deadline_misses"],
                    row["timing"]["deadline_miss_fraction"] * 100,
                    row["timing"]["metrics_ms"]["release_jitter_ms"]["p99"],
                    row["timing"]["metrics_ms"]["period_ms"]["p99"],
                    row["resources"]["aggregate_cpu_percent_one_core_mean"],
                    pss["median"] if pss else None,
                ]
            )
    report = [
        "# Passive sequential × concurrent comparison",
        "",
        plan["scenario"],
        "",
        f"{plan['repetitions']} runs × {plan['duration_s']:g} s per mode; {plan['warmup_s']:g} s warmup; alternating paired order.",
        "",
        "| Mode | Completed cycles | Misses / fraction | Jitter p99 (ms) | Period p99 (ms) | Median run CPU (% one core) | Median run PSS (MiB) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for mode in ("sequential", "concurrent"):
        data = summary["pooled_timing"][mode]
        selected = [row for row in runs if row["architecture"] == mode]
        cpu = statistics.median(
            row["resources"]["aggregate_cpu_percent_one_core_mean"] for row in selected
        )
        pss = [
            row["resources"]["pss_sum_mib"]["median"]
            for row in selected
            if row["resources"]["pss_sum_mib"]
        ]
        memory = f"{statistics.median(pss):.2f}" if pss else "unknown"
        report.append(
            f"| {mode} | {data['samples']} | {data['deadline_misses']} / {data['deadline_miss_fraction'] * 100:.3f}% | {data['metrics_ms']['release_jitter_ms']['p99']:.3f} | {data['metrics_ms']['period_ms']['p99']:.3f} | {cpu:.2f} | {memory} |"
        )
    report += [
        "",
        "CPU includes backend and all descendant processes (including IPC resource helpers), not just the API PID.",
        "Pooled quantiles are recalculated from raw cycles, never averaged run percentiles.",
        "",
        "## Paired differences (concurrent minus sequential)",
        "",
        "| Pair | Deadline miss rate (percentage points) | Jitter p99 (ms) | Mean CPU (percentage points) |",
        "|---|---:|---:|---:|",
    ]
    for row in summary["paired_deltas_concurrent_minus_sequential"]:
        report.append(
            f"| {row['pair']} | {row['deadline_miss_rate_delta_pp']:+.3f} | {row['jitter_p99_delta_ms']:+.3f} | {row['cpu_mean_delta_pp']:+.2f} |"
        )
    report += ["", "## Limits", ""] + ["- " + value for value in summary["limitations"]]
    warnings = [f"Run {row['index']}: {warning}" for row in runs for warning in row["warnings"]]
    report += ["", "## Environment warnings", ""] + (
        ["- " + value for value in warnings]
        if warnings
        else ["No active throttling or process-tree changes were reported at the sampled points."]
    )
    report += [
        "",
        "See `analysis.json`, `runs.csv`, per-run manifests/resources and compressed raw cycles for reproducibility.",
        "",
    ]
    report += ["", "Offline charts: [charts.html](charts.html).", ""]
    (folder / "report.md").write_text("\n".join(report), encoding="utf-8")
    write_charts(folder, runs, pooled)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = analyze(args.directory)
    print(json.dumps(result["pooled_timing"], indent=2))
