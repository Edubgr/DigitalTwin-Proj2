import asyncio
import gzip
import json
import math
import time
from types import SimpleNamespace

import pytest

from tools import run_approved_path as runner


def test_physical_runner_requires_explicit_execute_before_connecting():
    with pytest.raises(ValueError, match="explicit"):
        asyncio.run(runner.execute(SimpleNamespace(execute=False)))


class Socket:
    def __init__(self, failure=False):
        self.messages = [{"type": "welcome", "session_id": "operator"}]
        self.sent = []
        self.running = False
        self.run_id = None
        self.sequence = 0
        self.failure = failure

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.messages:
            return json.dumps(self.messages.pop(0))
        await asyncio.sleep(0.01)
        self.sequence += 1
        trajectory = {
            "run_id": self.run_id,
            "phase": "complete" if self.run_id else "holding",
            "reference": [90] * 3,
        }
        return json.dumps(
            {
                "type": "feedback",
                "timestamp": time.perf_counter(),
                "hardware_ready": True,
                "position": [90] * 3,
                "joint_position": [0] * 3,
                "pwm": [0] * 3,
                "telemetry": {
                    "valid": True,
                    "received_at": time.perf_counter(),
                    "sequence": self.sequence,
                },
                "execution": {
                    "architecture": "current_asyncio_backend",
                    "running": self.running,
                    "real_running": self.running,
                    "owner_id": "operator" if self.running else None,
                    "trajectory": trajectory,
                    "warnings": [{"code": "motor_not_moving"}]
                    if self.failure and self.run_id
                    else [],
                },
            }
        )

    async def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        if message["type"] == "start_execution":
            self.running = True
            self.messages.append({"type": "execution_ack"})
        if message["type"] == "start_real_trajectory":
            self.run_id = message["request_id"]
            self.messages.append(
                {
                    "type": "physical_ack",
                    "request_id": message["request_id"],
                    "execution": {"trajectory": {"run_id": self.run_id}},
                }
            )
        if message["type"] == "stop":
            self.running = False


def arguments(tmp_path):
    goals = [[0.5] * 3, [1.0] * 3]
    bundle = {
        "model": {
            "fingerprint": "test",
            "joints": [
                {"name": str(i), "zero_degrees": 90, "direction": 1, "min": 0, "max": 180}
                for i in range(3)
            ],
        },
        "viewer_degrees": goals,
        "start_q": [0] * 3,
        "velocity_scale": 0.1,
        "plans": [
            {
                "ok": True,
                "points": [{"t": 0, "q": [0] * 3}, {"t": 0.1, "q": list(map(math.radians, goal))}],
            }
            for goal in goals
        ],
    }
    plan = tmp_path / "approved.json"
    plan.write_text(json.dumps(bundle))
    return SimpleNamespace(
        execute=True,
        plan=plan,
        output=tmp_path / "result.json.gz",
        architecture="current_asyncio_backend",
        url="unused",
    )


def test_exactly_one_cycle_no_gripper_and_confirmed_stop(tmp_path, monkeypatch):
    socket = Socket()
    monkeypatch.setattr(runner.websockets, "connect", lambda url: socket)
    args = arguments(tmp_path)
    bundle = json.loads(args.plan.read_text())
    bundle["plans"][0]["points"][-1]["q"][0] += .005
    args.plan.write_text(json.dumps(bundle))
    asyncio.run(runner.execute(args))
    with gzip.open(args.output, "rt") as stream:
        result = json.load(stream)
    assert result["status"] == "completed" and result["stop_confirmed"]
    assert len(result["steps"]) == 2 and all(step["arrived"] for step in result["steps"])
    assert sum(message["type"] == "start_real_trajectory" for message in socket.sent) == 2
    assert not any(message["type"] == "set_gripper" for message in socket.sent)
    assert socket.sent[-1]["type"] == "stop" or not socket.running


def test_target_outside_moveit_tolerance_never_enables_run(tmp_path, monkeypatch):
    socket = Socket()
    monkeypatch.setattr(runner.websockets, "connect", lambda url: socket)
    args = arguments(tmp_path)
    bundle = json.loads(args.plan.read_text())
    bundle["plans"][0]["points"][-1]["q"][0] += .02
    args.plan.write_text(json.dumps(bundle))
    with pytest.raises(RuntimeError, match="not completed"):
        asyncio.run(runner.execute(args))
    assert not any(message["type"] == "start_execution" for message in socket.sent)


def test_movement_warning_stops_instead_of_advancing(tmp_path, monkeypatch):
    socket = Socket(failure=True)
    monkeypatch.setattr(runner.websockets, "connect", lambda url: socket)
    args = arguments(tmp_path)
    with pytest.raises(RuntimeError, match="not completed"):
        asyncio.run(runner.execute(args))
    with gzip.open(args.output, "rt") as stream:
        result = json.load(stream)
    assert result["status"] == "stopped_early" and result["stop_confirmed"]
    assert sum(message["type"] == "start_real_trajectory" for message in socket.sent) == 1
