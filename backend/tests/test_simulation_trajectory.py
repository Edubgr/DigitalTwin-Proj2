import asyncio
import copy
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from config import DEFAULT_PID_GAINS
from control import RobotControl
from simulation.model_loader import load_model
from simulation.service import SimulationService
from simulation.trajectory import SimulationTrajectory
from websocket_api import RobotWebSocket

PROFILE = Path(__file__).resolve().parents[1] / "robot_profile.yaml"
NAMES = ["revbase", "revlink1", "relink2"]


@pytest.fixture(scope="module")
def model():
    return load_model(PROFILE)


@pytest.fixture
def simulation(model, monkeypatch):
    monkeypatch.setattr("simulation.service.load_model", lambda path: model)
    service = SimulationService(PROFILE)
    service.initialize()
    return service


def reference():
    return {
        "joint_names": NAMES.copy(),
        "reset_start": True,
        "points": [
            {"t": 0, "q": [0, 1.2, 0]},
            {"t": 0.4, "q": [0.4, 1.5, 0.3]},
        ],
    }


def advance(simulation, count):
    gains = {f"motor_{i}": DEFAULT_PID_GAINS.copy() for i in range(3)}
    for _ in range(count):
        simulation.step([0, 0, 0], gains, 0.01)


def test_native_clock_samples_reference_and_dynamics_independently(simulation):
    simulation.start_reference(reference())
    advance(simulation, 20)
    state = simulation.snapshot()
    assert state["trajectory"]["elapsed"] == pytest.approx(0.2)
    assert state["joint_target"] == pytest.approx([0.2, 1.35, 0.15])
    assert np.max(np.abs(np.array(state["joint_position"]) - state["joint_target"])) > 0.001
    assert state["trajectory"]["phase"] == "playing"
    advance(simulation, 400)
    state = simulation.snapshot()
    assert state["trajectory"]["phase"] == "complete"
    assert state["running"]
    assert state["joint_target"] == pytest.approx([0.4, 1.5, 0.3])
    assert np.max(np.abs(state["error"])) < 1


def test_single_point_reference_is_valid(model):
    data = reference()
    data["points"] = [data["points"][0]]
    path = SimulationTrajectory.from_request(data, model)
    assert path.duration == 0
    assert path.sample(10) == path.sample(0)


def test_joint_names_reorder_motor_calibration(model):
    data = reference()
    data["joint_names"].reverse()
    for point in data["points"]:
        point["q"].reverse()
    ordered = SimulationTrajectory.from_request(reference(), model)
    reordered = SimulationTrajectory.from_request(data, model)
    assert reordered.sample(0.2) == ordered.sample(0.2)


@pytest.mark.parametrize(
    "fault", ["names", "duplicate_names", "time", "duplicate_time", "nan", "limits", "shape"]
)
def test_invalid_reference_does_not_replace_active_trajectory(simulation, fault):
    simulation.start_reference(reference())
    before = simulation.snapshot()
    data = reference()
    if fault == "names":
        data["joint_names"][0] = "missing"
    elif fault == "duplicate_names":
        data["joint_names"][0] = data["joint_names"][1]
    elif fault == "time":
        data["points"][0]["t"] = -1
    elif fault == "duplicate_time":
        data["points"][1]["t"] = 0
    elif fault == "nan":
        data["points"][1]["q"][0] = float("nan")
    elif fault == "limits":
        data["points"][1]["q"][0] = 3.0
    else:
        data["points"][1]["q"] = [0]
    with pytest.raises(ValueError):
        simulation.start_reference(data)
    assert simulation.snapshot()["trajectory"]["generation"] == before["trajectory"]["generation"]
    assert simulation.running


def test_next_path_preserves_simulated_response_unless_reset_requested(simulation):
    simulation.start_reference(reference())
    advance(simulation, 20)
    before = simulation.engine.position
    next_path = reference()
    next_path["reset_start"] = False
    simulation.start_reference(next_path)
    assert simulation.engine.position == pytest.approx(before)
    assert simulation.engine.data.time > 0
    simulation.start_reference(reference())
    assert simulation.engine.data.time == 0
    assert simulation.engine.position == pytest.approx([0, 1.2, 0])


def test_streaming_reference_is_independent_of_physical_target_updates(simulation):
    simulation.start_reference(reference(), streaming=True)
    simulation.stream_reference({"joint_names": NAMES, "q": [0.2, 1.4, 0.1]})
    advance(simulation, 20)
    assert simulation.snapshot()["joint_target"] == pytest.approx([0.2, 1.4, 0.1])
    assert simulation.snapshot()["reference_mode"] == "viewer_stream"
    simulation.pause()
    with pytest.raises(ValueError):
        simulation.stream_reference({"joint_names": NAMES, "q": [0, 1, 0]})


def test_protocol_does_not_enable_or_stop_physical_pid(simulation, tmp_path):
    esp = MagicMock()
    esp.connected = True
    control = RobotControl(esp)
    control.attach_simulation(simulation)
    api = RobotWebSocket(control, tmp_path / "pid.json")
    websocket = AsyncMock()
    asyncio.run(api.dispatch(websocket, {"type": "start_simulation_trajectory", **reference()}))
    assert not control.control_enabled
    esp.send_command.assert_not_called()
    esp.stop.assert_not_called()
    control.control_enabled = True
    asyncio.run(api.dispatch(websocket, {"type": "stop_simulation"}))
    assert control.control_enabled
    assert not simulation.running
    esp.stop.assert_not_called()


def test_real_scope_preserves_trajectory_and_dashboard_targets_take_control(simulation, tmp_path):
    control = RobotControl(MagicMock())
    control.attach_simulation(simulation)
    simulation.start_reference(reference())
    api = RobotWebSocket(control, tmp_path / "pid.json")
    asyncio.run(
        api.dispatch(AsyncMock(), {"type": "set_targets", "targets": [30, 40, 50], "scope": "real"})
    )
    assert simulation.reference_mode == "trajectory"
    asyncio.run(api.dispatch(api.owner, {"type": "set_targets", "targets": [30, 40, 50]}))
    assert simulation.reference_mode == "external"
    assert simulation.trajectory is None


def test_pose_reset_uses_profile_mapping_not_operational_slider_window(simulation):
    simulation.reset_reference({"joint_names": NAMES, "points": [{"t": 0, "q": [0.2, 1.0, -0.1]}]})
    assert simulation.snapshot()["joint_position"] == pytest.approx([0.2, 1.0, -0.1])
    joint = simulation.description.joints[0]
    assert simulation.snapshot()["position"][0] == pytest.approx(
        joint.zero_degrees + joint.direction * np.rad2deg(0.2)
    )
    assert not simulation.running


def test_reference_validation_respects_reversed_profile_order(model):
    reversed_model = copy.deepcopy(model)
    reversed_model.joints.reverse()
    path = SimulationTrajectory.from_request(reference(), reversed_model)
    ordered = SimulationTrajectory.from_request(reference(), model)
    assert path.sample(0.2) == ordered.sample(0.2)[::-1]
