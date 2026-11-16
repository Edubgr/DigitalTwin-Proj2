import asyncio
import copy
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from control import RobotControl
from execution import PhysicalExecution
from experiments import ExperimentStore
from fastapi import WebSocketDisconnect
from model_manifest import kinematic_identity
from pid_config import pid_snapshot
from replay import replay_session
from serial_manager import ESP32Serial
from simulation.model_loader import load_model
from simulation.service import SimulationService
from websocket_api import RobotWebSocket


class Clock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


@pytest.fixture
def device():
    clock = Clock()
    esp = ESP32Serial(time_fn=clock)
    esp.serial = MagicMock()
    esp.serial.is_open = True
    esp.serial.write.side_effect = lambda payload: len(payload)
    esp.running = True
    yield esp, clock
    esp.close()


def frame(esp, sequence=1, device_ms=100, ack=0, status=0):
    esp._process_data(f"FB2,{sequence},{device_ms},2048,2048,2048,{ack},0,0,0,{status}")


@pytest.fixture(scope="module")
def model():
    return load_model(Path(__file__).resolve().parents[1] / "robot_profile.yaml")


def test_no_sample_stale_sample_and_legacy_are_not_eligible_for_run(device):
    esp, clock = device
    assert esp.connected and not esp.telemetry_valid and not esp.ready
    control = RobotControl(esp)
    assert not control.feedback()["robot"]
    with pytest.raises(ValueError):
        control.enable()
    esp._process_data("FB,2048,2048,2048")
    assert esp.telemetry_valid and not esp.ready
    frame(esp)
    assert esp.ready
    clock.value += 0.3
    assert not esp.ready
    assert not control.feedback()["robot"]


def test_delayed_packet_does_not_refresh_acquisition_time(device):
    esp, clock = device
    frame(esp, 1, 100)
    clock.value += 1
    frame(esp, 2, 110)
    assert esp.get_feedback()["age"] > 0.9
    assert not esp.telemetry_valid


def test_feedback_sequence_wrap_and_restart_detection(device):
    esp, clock = device
    frame(esp, 0xFFFFFFFF, 0xFFFFFFF0)
    clock.value += 0.02
    frame(esp, 0, 4)
    assert esp.get_feedback()["sequence"] == 0
    frame(esp, 0, 4)
    assert esp.invalid_frames == 1
    esp._process_data("READY,DT2,1.0")
    assert not esp.ready and esp.last_error is None
    frame(esp, 1, 10)
    assert esp.ready


def test_partial_write_and_timeout_do_not_update_successful_command(device):
    esp, clock = device
    frame(esp)
    esp.serial.write.side_effect = lambda payload: 0
    with pytest.raises(ConnectionError):
        esp.send_command(100, 100, 100)
    assert esp.command == [0, 0, 0]
    assert not esp.ready


def test_applied_pwm_and_ack_are_distinct_from_requested_pwm(device):
    esp, clock = device
    frame(esp)
    esp.arm_control()
    esp.send_command(10, 0, 0)
    esp._process_data("FB2,2,110,2048,2048,2048,1,60,0,0,0")
    state = esp.get_feedback()
    assert state["command"] == [10, 0, 0]
    assert state["applied_command"] == [60, 0, 0]
    assert state["ack_command_id"] == 1
    clock.value += 0.3
    assert not esp.commands_healthy


def test_modern_stop_disarms_instead_of_sending_an_armed_zero_command(device):
    esp, clock = device
    frame(esp)
    esp.stop()
    esp.serial.write.assert_called_with(b"STOP\n")


def test_revalidation_does_not_accept_old_reader_epoch(device):
    esp, clock = device
    frame(esp)
    epoch = esp.boot_id
    esp._invalidate()
    esp._process_data("FB2,2,110,2048,2048,2048,0,0,0,0,0", epoch=epoch)
    assert not esp.telemetry_valid


def test_arming_requires_a_full_fresh_filter_window_after_ack(device):
    esp, clock = device
    frame(esp)
    esp.arm_control()
    esp.send_command(0, 0, 0)
    for index in range(1, 8):
        frame(esp, index + 1, 100 + index, ack=1)
    assert not esp.armed_confirmed
    frame(esp, 9, 108, ack=1)
    assert esp.armed_confirmed


def test_arming_holds_measured_pose_instead_of_zero_target(device, model):
    esp, clock = device
    frame(esp)
    control = RobotControl(esp)
    simulation = MagicMock()
    simulation.description = model
    control.attach_simulation(simulation)
    control.enable()
    measured = control._positions(esp.get_feedback())
    assert control.targets == measured
    assert [control.motor_command(i, value) for i, value in enumerate(measured)] == [0, 0, 0]


def test_observer_disconnect_preserves_owner_and_owner_disconnect_stops(device, tmp_path):
    async def scenario():
        esp, clock = device
        frame(esp)
        control = RobotControl(esp)
        api = RobotWebSocket(control, tmp_path / "pid.json")
        esp.wait_armed = lambda: None
        owner = AsyncMock()
        await api.dispatch(owner, {"type": "enable_pid"})
        observer = AsyncMock()
        observer.receive_text.side_effect = WebSocketDisconnect()
        await api.endpoint(observer)
        assert control.control_enabled and api.owner is owner
        with pytest.raises(ValueError, match="observer"):
            await api.dispatch(observer, {"type": "set_target", "target": 20})
        owner.receive_text.side_effect = WebSocketDisconnect()
        await api.endpoint(owner)
        assert not control.control_enabled and api.owner is None

    asyncio.run(scenario())


def test_owner_lease_expiry_stops_without_locking_out_the_next_run(device, tmp_path):
    esp, clock = device
    frame(esp)
    control = RobotControl(esp)
    api = RobotWebSocket(control, tmp_path / "pid.json")
    esp.wait_armed = lambda: None
    asyncio.run(api.dispatch(AsyncMock(), {"type": "enable_pid"}))
    api.owner_seen = time.monotonic() - 4
    api.expire_owner()
    assert not control.control_enabled
    assert any(
        warning["code"] == "communication_lost" for warning in control.execution_state()["warnings"]
    )
    control.enable()
    assert control.control_enabled
    assert "fault" not in control.execution_state()


def test_serial_readiness_recovers_automatically_on_fresh_telemetry(device):
    esp, clock = device
    frame(esp)
    esp.last_error = "Temporary serial failure"
    assert not esp.ready
    frame(esp, sequence=2, device_ms=110)
    assert esp.ready and esp.get_feedback()["error"] is None
    assert "fault" not in esp.get_feedback()


def test_physical_timeout_warns_and_keeps_waiting_without_false_success(model):
    execution = PhysicalExecution()
    positions = [90, 90, 90]
    start = [joint.to_radians(value) for joint, value in zip(model.joints, positions, strict=True)]
    goal = start.copy()
    goal[0] += 2.6 * 3.141592653589793 / 180
    execution.start(
        {
            "joint_names": [joint.name for joint in model.joints],
            "points": [{"t": 0, "q": start}, {"t": 1, "q": goal}],
        },
        model,
        0,
        positions,
    )
    for i in range(950):
        execution.update(
            i * 0.01,
            0.01,
            [92.6, 90, 90],
            positions,
            {"received_at": i * 0.01, "sequence": i, "applied_command": [0, 0, 0]},
            model,
        )
    assert execution.phase == "settling" and execution.error is None
    assert execution.path is not None
    assert any(warning["code"] == "arrival_timeout" for warning in execution.warnings)
    arrived = list(execution.path.positions[-1])
    for i in range(950, 965):
        execution.update(i * 0.01, 0.01, arrived, arrived, {"received_at": i * 0.01}, model)
    assert execution.phase == "complete"


def test_stalled_motor_warns_without_cancelling_reference(model):
    execution = PhysicalExecution()
    positions = [90, 90, 90]
    execution.arm(positions)
    for i in range(400):
        execution.update(
            i * 0.01,
            0.01,
            [120, 90, 90],
            positions,
            {"received_at": i * 0.01, "applied_command": [60, 0, 0]},
            model,
        )
    assert execution.phase == "holding" and execution.error is None
    assert execution.reference[0] > 100
    assert any(
        warning["code"] == "motor_not_moving" and "revbase" in warning["component"]
        for warning in execution.warnings
    )


def test_recording_failure_does_not_disable_physical_control():
    esp = MagicMock()
    esp.get_feedback.return_value = {"position": [2048] * 3, "applied_command": [0] * 3}
    control = RobotControl(esp)
    control.control_enabled = True
    control.recording_active = control.test_running = True
    control.experiment_id = "recording-with-disk-failure"
    control.store = MagicMock()
    control.store.sample.side_effect = OSError("Disk full")
    control.record_sample([90] * 3, [0] * 3)
    assert control.control_enabled and "fault" not in control.execution_state()
    assert not control.recording_active and not control.test_running
    assert any(
        warning["component"] == "Recording" and "Disk full" in warning["message"]
        for warning in control.execution_state()["warnings"]
    )
    esp.request_stop.assert_not_called()


def test_broken_feedback_reports_component_and_stream_recovers(tmp_path):
    async def scenario():
        control = RobotControl(MagicMock())
        control.feedback = MagicMock(
            side_effect=[ValueError("Invalid feedback value"), {"type": "feedback"}]
        )
        api = RobotWebSocket(control, tmp_path / "pid.json")
        client = AsyncMock()
        received = []
        recovered = asyncio.Event()

        async def capture(payload):
            received.append(json.loads(payload))
            if received[-1]["type"] == "feedback":
                recovered.set()

        client.send_text.side_effect = capture
        api.clients.add(client)
        task = asyncio.create_task(api.broadcast_feedback())
        try:
            await asyncio.wait_for(recovered.wait(), 2)
            assert received[0]["type"] == "warning"
            assert received[0]["warning"]["component"] == "Feedback broadcaster"
            assert "Invalid feedback value" in received[0]["warning"]["message"]
            control.esp32.request_stop.assert_not_called()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_physical_completion_requires_consecutive_fresh_still_samples(model):
    execution = PhysicalExecution()
    positions = [90, 90, 90]
    q = [joint.to_radians(value) for joint, value in zip(model.joints, positions, strict=True)]
    execution.start(
        {"joint_names": [joint.name for joint in model.joints], "points": [{"t": 0, "q": q}]},
        model,
        0,
        positions,
    )
    for i in range(9):
        execution.update(
            i * 0.01, 0.01, positions, positions, {"received_at": i * 0.01, "sequence": i}, model
        )
    assert execution.phase == "settling"
    for i in range(9, 15):
        execution.update(
            i * 0.01, 0.01, positions, positions, {"received_at": i * 0.01, "sequence": i}, model
        )
    assert execution.phase == "complete"


def test_model_identity_changes_with_inertia_even_if_joint_names_match(model):
    root = ET.fromstring(model.original_urdf)
    mass = root.find("link[@name='link1_1']/inertial/mass")
    mass.set("value", str(float(mass.get("value")) * 2))
    xml = ET.tostring(root, encoding="unicode")
    assert kinematic_identity(xml) != kinematic_identity(model.original_urdf)


def test_experiment_store_survives_reopen_and_contains_manifest_metrics(tmp_path):
    path = tmp_path / "experiments.sqlite"
    store = ExperimentStore(path)
    store.open()
    run = store.start(
        {"pid": {"kp": 16}, "urdf": "<robot/>", "calibration": {"zero": 90}},
        {"mesh": b"mesh-example"},
    )
    store.sample(run, {"time": 0, "residual": [1, 2], "simulation": {"time": 0}})
    store.sample(run, {"time": 1, "residual": [1, -2], "simulation": {"time": 1}})
    store.event(run, {"type": "stop"})
    store.close()
    reopened = ExperimentStore(path)
    reopened.open()
    try:
        result = reopened.get(run)
        assert result["manifest"]["urdf"] == "<robot/>"
        assert result["metrics"]["rmse_degrees"] == [1, 2]
        assert result["metrics"]["simulation_real_time_factor"] == 1
        assert result["events"][0]["type"] == "stop"
        assert result["artifacts_base64"] and result["recording_complete"]
    finally:
        reopened.close()


def test_replica_matches_physical_small_error_rules(model, monkeypatch):
    monkeypatch.setattr("simulation.service.load_model", lambda path: copy.deepcopy(model))
    simulation = SimulationService("unused.yaml")
    simulation.initialize()
    simulation.configure({"controller_mode": "hardware_replica"})
    simulation.start()
    assert not simulation.controller.continuous
    simulation.controller.reset(enabled=True)
    assert simulation.controller.command(0, 90, 89.8) == 0
    simulation.controller.reset(enabled=True)
    assert simulation.controller.command(0, 90, 88.9) == 60
    assert simulation.snapshot()["controller_mode"] == "hardware_replica"


def test_complete_archived_session_replays_offline_with_verified_assets(model, monkeypatch):
    monkeypatch.setattr("simulation.service.load_model", lambda path: copy.deepcopy(model))
    simulation = SimulationService("unused.yaml")
    simulation.initialize()
    esp = MagicMock()
    esp.connected = esp.ready = False
    esp.get_feedback.return_value = {
        "position": [2048] * 3,
        "command": [0] * 3,
        "servo": None,
        "valid": False,
        "applied_command": [None] * 3,
    }
    control = RobotControl(esp)
    control.attach_simulation(simulation)
    control.start_execution("simulation")
    control.targets[:] = [100, 95, 85]
    store = ExperimentStore(":memory:")
    store.open()
    control.store = store
    try:
        control.start_recording()
        for index in range(50):
            simulation.step(control.targets, pid_snapshot(control.pid), 0.01)
            control.timestamp = control.test_start_time + index * 0.01
            control.record_sample([90, 90, 90], [0, 0, 0])
        control.stop_recording()
        store.queue.join()
        session = store.get(control.experiment_id)
        # Replay must use the archived URDF rather than the fixture loader.
        monkeypatch.undo()
        result = replay_session(session)
        assert result["samples_replayed"] == 49
        assert result["maximum_error_degrees"] < 0.001
        assert session["artifacts_base64"] and session["recording_complete"]
    finally:
        store.close()


def test_delayed_gripper_command_cannot_cross_stop_and_rearm():
    esp = MagicMock()
    esp.connected = esp.ready = True
    esp.get_feedback.return_value = {"position": [2048] * 3, "command": [0] * 3, "servo": None}
    control = RobotControl(esp)
    control.enable()
    websocket = AsyncMock()
    api = RobotWebSocket(control, Path("unused-pid.json"))
    api.owner = websocket

    def delayed_servo(closed, allowed):
        control.stop_motors()
        control.enable()
        assert not allowed()
        raise RuntimeError("RUN anterior interrompido")

    esp.set_servo.side_effect = delayed_servo
    asyncio.run(
        api.handle_gripper(websocket, {"closed": True, "mode": "run", "request_id": "old-run"})
    )
    assert json.loads(websocket.send_text.call_args.args[0])["ok"] is False


def test_closed_experiment_does_not_receive_next_session_events(model, monkeypatch):
    monkeypatch.setattr("simulation.service.load_model", lambda path: copy.deepcopy(model))
    simulation = SimulationService("unused.yaml")
    simulation.initialize()
    esp = MagicMock()
    esp.get_feedback.return_value = {"position": [2048] * 3, "command": [0] * 3, "servo": None}
    control = RobotControl(esp)
    control.attach_simulation(simulation)
    store = ExperimentStore(":memory:")
    store.open()
    control.store = store
    try:
        control.start_recording()
        first = control.experiment_id
        control.record_event("reference", label="first")
        control.stop_recording()
        control.record_event("reference", label="unrecorded")
        control.start_recording()
        second = control.experiment_id
        control.record_event("reference", label="second")
        control.stop_recording()
        store.queue.join()
        assert [
            event["label"] for event in store.get(first)["events"] if event["type"] == "reference"
        ] == ["first"]
        assert [
            event["label"] for event in store.get(second)["events"] if event["type"] == "reference"
        ] == ["second"]
    finally:
        store.close()
