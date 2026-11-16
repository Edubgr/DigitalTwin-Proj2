"""Reproducible, accelerated gain comparison against the current virtual plant.

Run from the repository root: python backend/tools/tune_pid.py --stage baseline
No serial connection or PID configuration writes are performed.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import PWM_MIN
from simulation.service import SimulationService

CASES = {
    "base_40": [40, 90, 80],
    "shoulder_40": [90, 40, 80],
    "elbow_40": [90, 90, 40],
    "coupled": [120, 60, 110],
    "reverse": [30, 130, 30],
    "all_40": [40, 40, 40],
    "near_lower_limits": [10, 10, 10],
    "near_upper_limits": [170, 170, 170],
}


def evaluate(simulation, gains, seconds, cases, compensation=False):
    configuration = {
        f"motor_{i}": dict(zip(("kp", "ki", "kd"), gains, strict=True)) for i in range(3)
    }
    results = []
    for name in cases:
        target = np.array(CASES[name])
        simulation.reset()
        simulation.configure({"gravity_enabled": True, "compensation_enabled": compensation})
        simulation.start()
        errors, commands = [], []
        for _ in range(round(seconds / 0.01)):
            simulation.step(target, configuration, 0.01)
            errors.append(target - np.array(simulation.engine.positions_degrees()))
            commands.append(simulation.pwm.copy())
            if simulation.error:
                raise RuntimeError(simulation.error)
        errors = np.array(errors)
        commands = np.array(commands)
        change = target - np.array([90, 90, 80])
        progress = (change - errors) * np.sign(change)
        overshoot = np.maximum(0, progress - np.abs(change))[:, change != 0]
        outside = np.flatnonzero(np.any(np.abs(errors) > 1, axis=1))
        tail = slice(-round(min(2, seconds / 2) / 0.01), None)
        reversals = np.sum(commands[tail][1:] * commands[tail][:-1] < 0, axis=0)
        metrics = {
            "case": name,
            "mae": float(np.mean(np.abs(errors))),
            "tail_error": float(np.max(np.mean(np.abs(errors[tail]), axis=0))),
            "tail_span": float(np.max(np.ptp(errors[tail], axis=0))),
            "pwm_variation": float(np.mean(np.abs(np.diff(commands[tail], axis=0)))),
            "reversals": int(sum(reversals)),
            "motor_tail_error": np.mean(np.abs(errors[tail]), axis=0).tolist(),
            "motor_pwm_variation": np.mean(
                np.abs(np.diff(commands[tail], axis=0)), axis=0
            ).tolist(),
            "overshoot": float(np.max(overshoot)),
            "settling_1deg": float((outside[-1] + 1) * 0.01)
            if len(outside) and outside[-1] < len(errors) - 1
            else 0
            if not len(outside)
            else None,
        }
        metrics["score"] = (
            metrics["mae"]
            + 2 * metrics["tail_error"]
            + metrics["tail_span"]
            + 0.05 * metrics["pwm_variation"]
        )
        results.append(metrics)
    return {
        "gains": list(gains),
        "compensation": compensation,
        "controller": "continuous_pid" if simulation.controller.continuous else "legacy_pwm_floor",
        "model_id": simulation.description.fingerprint,
        "score": float(np.mean([result["score"] for result in results])),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage", choices=("baseline", "sweep", "refine", "validate"), default="baseline"
    )
    parser.add_argument("--seconds", type=float, default=6)
    parser.add_argument("--gains", nargs=3, type=float)
    parser.add_argument("--legacy-controller", action="store_true")
    args = parser.parse_args()
    simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
    simulation.initialize()
    if args.legacy_controller:
        simulation.controller.continuous = False
        simulation.controller.pwm_min = PWM_MIN
        for controller in simulation.controller.pid:
            controller.quantize_output = True
            controller.derivative_on_measurement = False
            controller.derivative_filter_tau = 0
            controller.conditional_integration = False
    candidates = [(2, 0, 0.02), (6, 0.2, 2)]
    cases = list(CASES)
    if args.stage == "sweep":
        candidates = [(p, i, d) for p in (4, 8, 12) for i in (1, 3, 6) for d in (0, 0.05, 0.15)]
        cases = ["base_40", "shoulder_40", "coupled"]
    if args.stage == "refine":
        candidates = [(8, 4, 0), (12, 6, 0), (12, 8, 0), (16, 8, 0), (16, 12, 0), (20, 10, 0)]
    if args.gains:
        candidates = [tuple(args.gains)]
    results = [evaluate(simulation, values, args.seconds, cases) for values in candidates]
    for result in sorted(results, key=lambda item: item["score"]):
        print(json.dumps(result), flush=True)
    if args.stage == "validate":
        for values in candidates:
            print(
                json.dumps(evaluate(simulation, values, args.seconds, cases, compensation=True)),
                flush=True,
            )


if __name__ == "__main__":
    main()
