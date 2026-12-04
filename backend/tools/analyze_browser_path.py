"""Offline analysis of the explicitly authorized matched-start native Path pair.

Reads saved JSON/gzip files only; never connects to hardware or network.
"""

import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing import summarize_cycles


def export_tables_and_chart(root, runs):
    rows = []
    for run in runs:
        timing = run["timing_window"]["summary"]
        rows.append(
            {
                "architecture": run["architecture"],
                "path_elapsed_s": run["path_elapsed_s"],
                "cycles": timing["samples"],
                "deadline_misses": timing["deadline_misses"],
                "deadline_miss_percent": 100 * timing["deadline_miss_fraction"],
                "jitter_p99_ms": timing["metrics_ms"]["release_jitter_ms"]["p99"],
                "execution_median_ms": timing["metrics_ms"]["execution_ms"]["median"],
                "schedule_resets": timing["schedule_resets"],
            }
        )
    with (root / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800" viewBox="0 0 1200 800" role="img" aria-labelledby="title desc" lang="en">',
        '<title id="title">Native Path comparison at 50 percent, one matched-start pair</title>',
        '<desc id="desc">Sequential and concurrent modes used the same three goals and equivalent initial feedback poses. One ordered pair is descriptive, not a statistical ranking. Both modes missed many 10 ms deadlines with simultaneous simulation enabled.</desc>',
        '<rect width="1200" height="800" fill="#f5f8fc"/>',
        "<style>text{font-family:Arial,sans-serif;fill:#17324d}.title{font-size:25px;font-weight:bold}.label{font-size:18px}.note{font-size:16px}</style>",
        '<text x="35" y="45" class="title">Native browser Path / 50% / one matched-start pair</text>',
    ]
    for n, (key, label) in enumerate(
        (
            ("path_elapsed_s", "Path elapsed (s), preparation excluded"),
            ("deadline_miss_percent", "Missed 10 ms deadlines (%)"),
            ("jitter_p99_ms", "Release jitter p99 (ms)"),
            ("execution_median_ms", "Cycle execution median (ms)"),
        )
    ):
        x = 35 + (n % 2) * 590
        y = 110 + (n // 2) * 270
        svg.append(f'<text x="{x}" y="{y}" class="label">{label}</text>')
        bound = 100 if key == "deadline_miss_percent" else max(r[key] for r in rows) * 1.25
        for i, r in enumerate(rows):
            top = y + 35 + i * 70
            width = 330 * r[key] / bound
            color = ("#2264a1", "#c16b22")[i]
            svg.append(f'<text x="{x}" y="{top + 22}" class="note">{r["architecture"]}</text>')
            svg.append(
                f'<rect x="{x + 110}" y="{top}" width="{width}" height="32" rx="3" fill="{color}"/>'
            )
            svg.append(
                f'<text x="{x + 120 + width}" y="{top + 23}" class="label">{r[key]:.3f}</text>'
            )
        svg.append(f'<text x="{x}" y="{y + 195}" class="note">Linear axis starts at zero.</text>')
    svg += [
        '<text x="35" y="705" class="note">Both sequences finished by native nominal-time progression, not confirmed settled arrival.</text>',
        '<text x="35" y="735" class="note">Simultaneous simulation ON. One pair, fixed order; no CPU/PSS sampling or physical IR pause events.</text>',
        '<text x="35" y="765" class="note">Different native replans and small initial-pose differences remain; do not infer universal superiority.</text>',
        "</svg>",
    ]
    (root / "comparison.svg").write_text("\n".join(svg), encoding="utf-8")


def analyze_run(folder):
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    with gzip.open(folder / "browser-trace.json.gz", "rt", encoding="utf-8") as f:
        trace = json.load(f)
    with gzip.open(folder / "timing.json.gz", "rt", encoding="utf-8") as f:
        timing = json.load(f)
    marker = result["measurement_start_browser_ms"]
    sent = [
        e
        for e in trace["sent"]
        if e["browser_ms"] >= marker and e["message"].get("type") == "start_real_trajectory"
    ]
    acks = [
        e
        for e in trace["received"]
        if e["browser_ms"] >= marker and e["message"].get("type") == "physical_ack"
    ]
    frames = [e for e in trace["received"] if e["message"].get("type") == "feedback"]
    active = [
        e for e in frames if e["browser_ms"] >= marker and e["message"]["execution"]["real_running"]
    ]
    assert len(sent) == len(acks) == 3, "The measured Path must have exactly three accepted steps"
    assert result["stop_confirmed"] and result["preparation"]["accepted"]
    steps = []
    for i, (ack, request) in enumerate(zip(acks, sent, strict=True)):
        rid = ack["message"]["execution"]["trajectory"]["run_id"]
        samples = [
            e for e in active if e["message"]["execution"]["trajectory"].get("run_id") == rid
        ]
        last = samples[-1]["message"]
        plan = request["message"]["points"]
        target = [
            j["zero_degrees"] + j["direction"] * math.degrees(q)
            for j, q in zip(result["model"]["joints"], plan[-1]["q"], strict=True)
        ]
        steps.append(
            {
                "step": i + 1,
                "goal_viewer_degrees": result["goals_viewer_degrees"][i],
                "run_id": rid,
                "planned_duration_s": plan[-1]["t"],
                "planned_start_viewer_degrees": list(map(math.degrees, plan[0]["q"])),
                "last_active_viewer_degrees": list(map(math.degrees, last["joint_position"])),
                "last_active_error_vs_planned_endpoint_degrees": [
                    t - p for t, p in zip(target, last["position"], strict=True)
                ],
                "native_complete_observed": any(
                    e["message"]["execution"]["trajectory"]["phase"] == "complete" for e in samples
                ),
                "last_active_phase": last["execution"]["trajectory"]["phase"],
                "feedback_samples": len(samples),
                "simulate": request["message"]["simulate"],
            }
        )
    first = next(
        e["message"]["telemetry"]["received_at"]
        for e in frames
        if e["browser_ms"] >= acks[0]["browser_ms"]
    )
    end = active[-1]["message"]["telemetry"]["received_at"]
    rows = [r for r in timing["samples"] if first <= r["started_s"] <= end]
    assert timing["samples"][0]["started_s"] <= first, "Timing ring no longer covers the start"
    pid = result["expected_physical_pid"]
    gains_equal = all(e["message"].get("physical_pid") == pid for e in frames)
    assert gains_equal, "Physical PID differs in recorded feedback"
    return {
        "architecture": result["expected_architecture"],
        "status": result["status"],
        "initial_viewer_degrees": result["measurement_initial_viewer_degrees"],
        "preparation_accepted": result["preparation"]["accepted"],
        "paired_initial_delta_degrees": result.get("paired_initial_delta_degrees"),
        "path_elapsed_s": result["path_finished_local_monotonic_s"]
        - result["path_clicked_local_monotonic_s"],
        "steps": steps,
        "physical_pid": pid,
        "physical_pid_equal_in_all_feedback": gains_equal,
        "stop_confirmed": result["stop_confirmed"],
        "presence_pause_frames_measured": sum(
            e["message"]["execution"].get("proximity_paused", False) for e in active
        ),
        "total_feedback_including_preparation": len(frames),
        "measured_active_feedback": len(active),
        "peak_absolute_pwm": [
            max(abs(e["message"]["pwm"][i] or 0) for e in active) for i in range(3)
        ],
        "timing_window": {
            "start_host_s": first,
            "end_host_s": end,
            "complete": True,
            "summary": summarize_cycles(rows),
        },
        "software": timing["software"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    root = args.folder
    runs = [analyze_run(root / mode) for mode in ("sequential", "concurrent")]
    delta = [
        b - a
        for a, b in zip(
            runs[0]["initial_viewer_degrees"], runs[1]["initial_viewer_degrees"], strict=True
        )
    ]
    planned_delta = [
        b - a
        for a, b in zip(
            runs[0]["steps"][0]["planned_start_viewer_degrees"],
            runs[1]["steps"][0]["planned_start_viewer_degrees"],
            strict=True,
        )
    ]
    assert max(map(abs, delta)) <= 2 and max(map(abs, planned_delta)) <= 2, (
        "Initial poses not equivalent"
    )
    assert runs[0]["physical_pid"] == runs[1]["physical_pid"]
    assert runs[0]["software"]["source_sha256"] == runs[1]["software"]["source_sha256"]
    result = {
        "status": "completed_one_matched_start_pair",
        "analysis_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "initial_pose_tolerance_degrees": 2,
        "paired_initial_delta_degrees": delta,
        "paired_first_plan_start_delta_degrees": planned_delta,
        "initial_pose_equivalence_verified": True,
        "runs": runs,
        "limitations": [
            "One sequential-then-concurrent pair, not a statistical ranking.",
            "Preparation by native Position 1 is excluded from Path measurement.",
            "Simultaneous simulation is enabled in both modes; this is not the idle workload.",
            "Same goals and speed, but each native step replans from feedback; plans need not be identical.",
            "Timed sequence completion is not proof of settled arrival; errors are mapped ADC estimates.",
            "Timing scope: first host feedback after first Path ACK to last active feedback. Browser duration uses only the client monotonic clock.",
            "No CPU/PSS acquisition or physical sensor pause in this pair.",
        ],
    }
    (root / "analysis.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    export_tables_and_chart(root, runs)
    print(
        json.dumps(
            {
                "status": result["status"],
                "initial_delta": delta,
                "first_plan_start_delta": planned_delta,
                "runs": [
                    {
                        "mode": r["architecture"],
                        "path_elapsed_s": r["path_elapsed_s"],
                        "timing": r["timing_window"]["summary"],
                        "steps": r["steps"],
                    }
                    for r in runs
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
