"""Read-only host timing collector; never enables RUN or sends motion commands."""

import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing import summarize_cycles


def fetch(base, **query):
    url = base.rstrip("/") + "/api/diagnostics/timing?" + urllib.parse.urlencode(query)
    with urllib.request.urlopen(url, timeout=8) as response:
        return json.load(response)


def collect(
    base,
    duration,
    poll_interval,
    output,
    scenario="Unspecified; document experimental conditions separately",
):
    output.mkdir(parents=True, exist_ok=False)
    baseline = fetch(base, limit=1)
    cursor = baseline["latest_cycle"]
    session = baseline["session_id"]
    rows = []
    gaps = 0
    started = time.monotonic()
    deadline = started + duration
    error = None
    try:
        with (output / "cycles.jsonl").open("w", encoding="utf-8") as stream:
            while time.monotonic() < deadline:
                time.sleep(min(poll_interval, max(0, deadline - time.monotonic())))
                result = fetch(base, after=cursor, limit=6000)
                if result["session_id"] != session:
                    raise RuntimeError(
                        "Backend restarted during collection; results must not be merged"
                    )
                for row in result["samples"]:
                    if row["cycle"] <= cursor:
                        continue
                    gaps += max(0, row["cycle"] - cursor - 1)
                    stream.write(json.dumps(row, allow_nan=False) + "\n")
                    rows.append(row)
                    cursor = row["cycle"]
                stream.flush()
    except Exception as exc:
        error = str(exc)
    finally:
        if rows:
            with (output / "cycles.csv").open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        manifest = {
            "schema": "host-loop-collection-v1",
            "source": base,
            "architecture": baseline["architecture"],
            "software": baseline.get("software"),
            "session_id": session,
            "requested_duration_s": duration,
            "elapsed_s": time.monotonic() - started,
            "poll_interval_s": poll_interval,
            "interval_ms": baseline["interval_ms"],
            "collection_gaps": gaps,
            "error": error,
            "scenario": scenario,
            "summary": summarize_cycles(rows),
        }
        (output / "summary.json").write_text(
            json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8"
        )
    if error:
        raise RuntimeError(error)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://eduardo.local:8000")
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--poll-interval", type=float, default=1)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--scenario", default="Unspecified; document experimental conditions separately"
    )
    args = parser.parse_args()
    if not 0 < args.duration <= 3600 or not 0.1 <= args.poll_interval <= 10:
        parser.error("duration must be in (0, 3600] seconds and poll-interval in [0.1, 10] seconds")
    print(
        json.dumps(
            collect(args.url, args.duration, args.poll_interval, args.output, args.scenario),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
