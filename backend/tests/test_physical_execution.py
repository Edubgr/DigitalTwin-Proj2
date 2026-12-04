"""Software-in-the-loop test of FB2/ACK and native physical execution, no port I/O."""

import asyncio
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from control import RobotControl
from execution import PhysicalExecution
from serial_manager import ESP32Serial
from simulation.service import SimulationService
from websocket_api import RobotWebSocket


def test_proximity_inhibition_stops_execution_without_automatic_restart():
    async def scenario():
        esp = MagicMock()
        sensor = {"available": True, "valid": True, "state": "blocked", "latched": True}
        esp.get_feedback.return_value = {"position": [2048] * 3, "proximity": sensor}
        control = RobotControl(esp)
        control.control_enabled = True
        task = asyncio.create_task(control.run())
        try:
            await asyncio.sleep(0.025)
            assert not control.control_enabled
            assert control.physical.phase == "cancelled"
            assert "Proximity:proximity_stop" in control.warnings
            esp.request_stop.assert_called()
            sensor.update(state="clear", latched=True)
            await asyncio.sleep(0.025)
            assert not control.control_enabled
            esp.arm_control.assert_not_called()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_real_run_rejects_unknown_echo_before_arming():
    esp = MagicMock()
    esp.get_feedback.return_value = {
        "proximity": {"available": True, "valid": False, "state": "unknown", "latched": True}
    }
    control = RobotControl(esp)
    with pytest.raises(ValueError, match="Presence sensor"):
        control.enable()
    esp.arm_control.assert_not_called()


def test_dashboard_run_holds_measured_pose_instead_of_previous_targets(tmp_path):
    async def scenario():
        esp = MagicMock()
        esp.connected = esp.ready = True
        esp.get_feedback.return_value = {"position": [1500, 2000, 2500]}
        simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
        simulation.initialize()
        control = RobotControl(esp)
        control.attach_simulation(simulation)
        control.targets[:] = [10, 20, 30]
        measured = control._positions(esp.get_feedback())
        api = RobotWebSocket(control, tmp_path / "pid.json")
        socket = AsyncMock()
        await api.dispatch(
            socket, {"type": "start_execution", "mode": "real", "hold_current": True}
        )
        assert control.targets == measured
        assert control.physical.reference == measured
        assert control.control_enabled and not control.arming
        import json

        assert json.loads(socket.send_text.call_args.args[0])["targets"] == measured

    asyncio.run(scenario())


def test_dashboard_simulation_run_holds_current_simulated_pose():
    simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
    simulation.initialize()
    simulation.reset([100, 120, 140])
    control = RobotControl(MagicMock())
    control.attach_simulation(simulation)
    control.targets[:] = [10, 20, 30]
    control.start_execution("simulation", hold_current=True)
    assert control.targets == pytest.approx([100, 120, 140])


def test_start_pose_difference_does_not_block_path_and_reference_stays_bounded():
    simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
    simulation.initialize()
    model = simulation.description
    execution = PhysicalExecution()
    measured = [joint.initial_degrees for joint in model.joints]
    execution.start(
        {
            "joint_names": [joint.name for joint in model.joints],
            "points": [{"t": 0, "q": [0.4, 0, 0]}, {"t": 1, "q": [0.5, 0, 0]}],
        },
        model,
        0,
        measured,
    )
    assert execution.phase == "playing"
    assert execution.reference == measured
    reference = execution.update(0.01, 0.01, measured, measured, {}, model)
    assert 0 < reference[0] - measured[0] < 0.02
    assert execution.phase == "playing" and execution.error is None
    # The next step is accepted even if the physical robot has not caught up.
    execution.start(
        {
            "joint_names": [joint.name for joint in model.joints],
            "points": [{"t": 0, "q": [0.5, 0, 0]}, {"t": 1, "q": [0.6, 0, 0]}],
        },
        model,
        1,
        measured,
    )
    assert execution.phase == "playing" and execution.reference == measured


class Board:
    def __init__(self, esp, responds=True):
        self.esp = esp
        self.is_open = True
        self.responds = responds
        self.lock = threading.RLock()
        self.positions = [90.0] * 3
        self.applied = [0] * 3
        self.ack = 0
        self.sequence = 0
        self.boot = time.perf_counter()

    def emit(self):
        with self.lock:
            self.sequence += 1
            milliseconds = int((time.perf_counter() - self.boot) * 1000)
            adc = [round(4095 * (1 - value / 180)) for value in self.positions]
            data = [self.sequence, milliseconds, *adc, self.ack, *self.applied, 0]
            self.esp._process_data("FB2," + ",".join(map(str, data)))

    def write(self, payload):
        with self.lock:
            fields = payload.decode().strip().split(",")
            if fields[0] == "CMD2":
                self.ack = int(fields[1])
                self.applied = [int(value) for value in fields[2:]]
            elif fields[0] == "STOP":
                self.applied = [0] * 3
            self.emit()
        return len(payload)

    def close(self):
        self.is_open = False

    async def run(self):
        while True:
            with self.lock:
                if self.responds:
                    self.positions = [
                        position + pwm / 255 * 20 * 0.01
                        for position, pwm in zip(self.positions, self.applied, strict=True)
                    ]
                self.emit()
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("responds", [True, False])
def test_native_executor_confirms_arrival_or_warns_without_browser_stream(responds, tmp_path):
    async def scenario():
        esp = ESP32Serial()
        board = Board(esp, responds)
        esp.serial, esp.running = board, True
        simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
        simulation.initialize()
        for _ in range(3):
            board.emit()
        control = RobotControl(esp)
        control.attach_simulation(simulation)
        api = RobotWebSocket(control, tmp_path / "pid.json")
        operator = AsyncMock()
        tasks = [asyncio.create_task(board.run()), asyncio.create_task(control.run())]
        try:
            await api.dispatch(operator, {"type": "enable_pid"})
            positions = control.targets.copy()
            start = [
                joint.to_radians(value)
                for joint, value in zip(simulation.description.joints, positions, strict=True)
            ]
            goal = start.copy()
            goal[0] += 5 * 3.141592653589793 / 180
            await api.dispatch(
                operator,
                {
                    "type": "start_real_trajectory",
                    "model_id": simulation.description.fingerprint,
                    "joint_names": [joint.name for joint in simulation.description.joints],
                    "points": [{"t": 0, "q": start}, {"t": 2, "q": goal}],
                },
            )
            deadline = time.perf_counter() + 7
            while time.perf_counter() < deadline and control.physical.phase not in (
                "complete",
                "cancelled",
            ):
                if not responds and control.physical.warnings:
                    break
                await api.dispatch(operator, {"type": "heartbeat"})
                await asyncio.sleep(0.05)
            if responds:
                assert control.physical.phase == "complete", control.execution_state()
                assert abs(control._positions(esp.get_feedback())[0] - positions[0] - 5) <= 2.5
            else:
                assert control.physical.phase != "complete", control.execution_state()
                assert control.physical.warnings
                assert control.control_enabled and "fault" not in control.execution_state()
        finally:
            control.stop_motors()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            esp.close()

    asyncio.run(scenario())
