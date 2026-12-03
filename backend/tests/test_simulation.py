import asyncio
import copy
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
import yaml
from config import DEFAULT_PID_GAINS
from control import RobotControl
from motor_controller import MotorController
from pid import PID
from pid_config import pid_snapshot
from simulation.actuators import Actuators
from simulation.engine import DynamicsEngine
from simulation.model_loader import load_model
from simulation.service import SimulationService
from websocket_api import RobotWebSocket

PROFILE = Path(__file__).resolve().parents[1] / "robot_profile.yaml"
PENDULUM = """<robot name="pendulum">
  <link name="base"/>
  <link name="rod"><inertial><origin xyz="0 0 -0.5"/>
    <mass value="1"/><inertia ixx="0.0833333333" iyy="0.0833333333" izz="0.001" ixy="0" ixz="0" iyz="0"/>
  </inertial></link>
  <joint name="hinge" type="revolute"><parent link="base"/><child link="rod"/>
    <axis xyz="0 1 0"/><limit lower="-1.5" upper="1.5" effort="8" velocity="3"/>
  </joint>
</robot>"""


@pytest.fixture
def pendulum_path(tmp_path):
    (tmp_path / "robot.urdf").write_text(PENDULUM)
    path = tmp_path / "profile.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "name": "Test pendulum",
                "urdf": "robot.urdf",
                "base_link": "base",
                "joints": [
                    {
                        "name": "hinge",
                        "min_degrees": -80,
                        "max_degrees": 80,
                        "initial_degrees": 30,
                        "stall_torque": 8,
                        "no_load_speed": 3,
                    }
                ],
            }
        )
    )
    return path


@pytest.fixture
def pendulum(pendulum_path):
    return load_model(pendulum_path)


@pytest.fixture(scope="module")
def current_model():
    return load_model(PROFILE)


def gains(count, kp=0):
    return {f"motor_{i}": {"kp": kp, "ki": 0, "kd": 0} for i in range(count)}


def hardware(connected=False):
    esp = MagicMock()
    esp.connected = connected
    esp.ready = connected
    esp.commands_healthy = True
    esp.get_feedback.return_value = {"position": [2048] * 3, "command": [0] * 3, "servo": None}
    return esp


def test_current_xacro_expands_without_ros_and_retains_fixed_gripper_mass(current_model):
    engine = DynamicsEngine(current_model)
    assert [joint.name for joint in current_model.joints] == ["revbase", "revlink1", "relink2"]
    assert engine.model.nv == 3
    root = ET.fromstring(current_model.original_urdf)
    moving_mass = sum(
        float(link.find("inertial/mass").get("value"))
        for link in root.findall("link")
        if link.get("name") != "base_link" and link.find("inertial/mass") is not None
    )
    assert sum(engine.model.body_mass) == pytest.approx(moving_mass)
    assert engine.positions_degrees() == pytest.approx([135, 135, 135])
    assert np.all(np.isfinite(engine.gravity_torque()))


def test_different_urdf_loads_without_changing_engine(pendulum):
    engine = DynamicsEngine(pendulum)
    assert engine.model.nv == 1
    assert engine.positions_degrees() == pytest.approx([30])
    assert engine.gravity_torque()[0] == pytest.approx(9.80665 * 0.5 * math.sin(math.pi / 6))


def test_gravity_torque_is_independent_of_velocity(pendulum):
    engine = DynamicsEngine(pendulum)
    stationary = engine.gravity_torque()
    engine.data.qvel[:] = 2
    assert engine.gravity_torque() == pytest.approx(stationary)


def test_no_gravity_and_no_torque_preserves_rest(pendulum):
    engine = DynamicsEngine(pendulum)
    engine.set_gravity(False)
    for _ in range(500):
        engine.step([0])
    assert engine.positions_degrees() == pytest.approx([30], abs=1e-10)
    assert engine.velocity == pytest.approx([0], abs=1e-10)


def test_gravity_moves_uncontrolled_pendulum(pendulum):
    engine = DynamicsEngine(pendulum)
    for _ in range(200):
        engine.step([0])
    assert engine.positions_degrees()[0] < 25
    assert engine.velocity[0] < 0


def test_pendulum_initial_acceleration_matches_rigid_body_equation(pendulum):
    engine = DynamicsEngine(pendulum)
    engine.step([0])
    inertia_at_joint = 0.0833333333 + 1 * 0.5**2
    expected = -9.80665 * 0.5 * math.sin(math.pi / 6) / inertia_at_joint
    assert engine.data.qacc[0] == pytest.approx(expected, rel=1e-7)


def test_gravity_compensation_holds_pose_without_pid(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    simulation.configure({"compensation_enabled": True})
    simulation.start()
    for _ in range(200):
        simulation.step([30], gains(1), 0.01)
    state = simulation.snapshot()
    assert state["position"] == pytest.approx([30], abs=1e-7)
    assert state["pid_pwm"] == [0]
    assert state["gravity_pwm"][0] != 0
    assert state["compensation_active"]
    assert state["time"] == pytest.approx(2)


def test_compensation_off_leaves_gravity_enabled(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    simulation.start()
    for _ in range(20):
        simulation.step([30], gains(1), 0.01)
    state = simulation.snapshot()
    assert state["gravity_enabled"]
    assert not state["compensation_enabled"]
    assert state["gravity_pwm"] == [0]
    assert state["position"][0] < 25


def test_compensation_without_gravity_adds_no_torque(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    simulation.configure({"gravity_enabled": False, "compensation_enabled": True})
    simulation.start()
    simulation.step([30], gains(1), 0.01)
    state = simulation.snapshot()
    assert state["compensation_enabled"] and not state["compensation_active"]
    assert state["gravity_pwm"] == pytest.approx([0])
    assert state["position"] == pytest.approx([30])


def test_pause_freezes_and_reset_clears_clock(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    simulation.start()
    simulation.step([30], gains(1), 0.01)
    simulation.pause()
    before = simulation.snapshot()
    for _ in range(10):
        simulation.step([0], gains(1), 0.01)
    after = simulation.snapshot()
    assert after["time"] == before["time"]
    assert after["position"] == before["position"]
    simulation.reset([45])
    assert simulation.snapshot()["time"] == 0
    assert simulation.snapshot()["position"] == pytest.approx([45])
    assert not simulation.running


def test_configuration_validation_is_atomic(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    with pytest.raises(ValueError):
        simulation.configure({"gravity_enabled": False, "compensation_enabled": "true"})
    assert simulation.gravity_enabled
    with pytest.raises(ValueError):
        simulation.reset([float("nan")])
    with pytest.raises(ValueError):
        simulation.reset([90])


def test_actuator_saturation_direction_and_friction(pendulum):
    actuators = Actuators(pendulum.joints)
    assert actuators.torque([999], [0]) == pytest.approx([8])
    assert actuators.torque([-999], [0]) == pytest.approx([-8])
    assert actuators.torque([255], [3]) == pytest.approx([0])
    assert actuators.torque([0], [3]) == pytest.approx([0])  # Coast, not electric brake.


def test_profile_order_is_not_mujoco_dof_order(current_model):
    reordered = copy.deepcopy(current_model)
    reordered.joints.reverse()
    engine = DynamicsEngine(reordered)
    engine.reset([100, 50, 120])
    assert engine.positions_degrees() == pytest.approx([100, 50, 120])
    engine.step([0.01, 0.02, 0.03])
    assert np.all(np.isfinite(engine.position))


@pytest.mark.parametrize("bad", ["missing_joint", "negative_mass", "invalid_limits", "bad_inertia"])
def test_invalid_model_is_rejected(pendulum_path, bad):
    path = pendulum_path.parent / "robot.urdf"
    source = path.read_text()
    if bad == "missing_joint":
        source = source.replace('name="hinge"', 'name="different"')
    elif bad == "negative_mass":
        source = source.replace('value="1"', 'value="-1"')
    elif bad == "invalid_limits":
        source = source.replace('upper="1.5"', 'upper="0.1"')
    else:
        source = source.replace('izz="0.001"', 'izz="10"')
    path.write_text(source)
    with pytest.raises(ValueError):
        load_model(pendulum_path)


def test_new_model_changes_fingerprint_and_gravity(pendulum_path):
    original = load_model(pendulum_path)
    path = pendulum_path.parent / "robot.urdf"
    path.write_text(path.read_text().replace('value="1"', 'value="2"'))
    changed = load_model(pendulum_path)
    assert original.fingerprint != changed.fingerprint
    assert DynamicsEngine(changed).gravity_torque() == pytest.approx(
        2 * DynamicsEngine(original).gravity_torque()
    )


def test_simulation_only_does_not_send_motor_commands(pendulum_path):
    async def scenario():
        simulation = SimulationService(pendulum_path)
        simulation.initialize()
        control = RobotControl(hardware())
        control.attach_simulation(simulation)
        control.start_execution("simulation")
        task = asyncio.create_task(control.run())
        try:
            await asyncio.sleep(0.06)
        finally:
            control.stop_motors()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        control.esp32.send_command.assert_not_called()
        assert simulation.snapshot()["time"] > 0
        assert len(control.feedback()["position"]) == 1

    asyncio.run(scenario())


def test_virtual_pid_does_not_mutate_physical_pid(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    control = RobotControl(hardware())
    control.attach_simulation(simulation)
    control.start_execution("simulation")
    simulation.step([60], pid_snapshot(control.pid), 0.01)
    assert control.pid[0].previous_time is None
    assert simulation.controller.pid[0].previous_time is not None


def test_real_modes_reject_disconnected_hardware_without_starting_twin(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    control = RobotControl(hardware())
    control.attach_simulation(simulation)
    for mode in ("real", "both"):
        with pytest.raises(ValueError):
            control.start_execution(mode)
        assert not simulation.running
        assert not control.control_enabled


def test_recording_includes_simulation_and_gravity_flags(pendulum_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    control = RobotControl(hardware())
    control.attach_simulation(simulation)
    control.start_execution("simulation")
    control.test_running = True
    simulation.configure({"gravity_enabled": False, "compensation_enabled": True})
    simulation.step(control.targets, pid_snapshot(control.pid), 0.01)
    control.record_sample([30], [0])
    row = control.test_data[0]
    assert row["simulation"]["model_id"] == simulation.description.fingerprint
    assert not row["simulation"]["gravity_enabled"]
    assert row["simulation"]["compensation_enabled"]
    assert not row["real_connected"]
    assert row["mode"] == "simulation"


def test_backend_test_profile_finishes_without_browser_timer():
    control = RobotControl(hardware())
    control.start_profile(0, "step_90")
    control.test_running = True
    control._update_profile(control.test_profile_start + 1.5)
    assert control.targets[0] == 90
    control._update_profile(control.test_profile_start + 2)
    assert not control.test_profile_active
    assert not control.test_running


def test_websocket_configuration_and_invalid_settings(pendulum_path, tmp_path):
    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    control = RobotControl(hardware())
    control.attach_simulation(simulation)
    api = RobotWebSocket(control, tmp_path / "pid.json")
    websocket = AsyncMock()
    asyncio.run(
        api.dispatch(
            websocket,
            {
                "type": "configure_simulation",
                "gravity_enabled": False,
                "compensation_enabled": True,
            },
        )
    )
    assert not simulation.gravity_enabled and simulation.compensation_enabled
    with pytest.raises(ValueError):
        asyncio.run(api.dispatch(websocket, {"type": "configure_simulation", "gravity_enabled": 1}))
    with pytest.raises(ValueError):
        asyncio.run(api.dispatch(websocket, {"type": "reset_simulation", "source": "real"}))


def test_bad_step_pauses_with_serializable_state_and_reset_recovers(pendulum_path):
    import json

    simulation = SimulationService(pendulum_path)
    simulation.initialize()
    simulation.start()
    simulation.step([float("nan")], gains(1), 0.01)
    assert not simulation.running
    assert simulation.error
    json.dumps(simulation.snapshot(), allow_nan=False)
    simulation.reset()
    simulation.start()
    simulation.step([30], gains(1), 0.01)
    assert simulation.running and not simulation.error


def test_both_mode_steps_virtual_and_real_controllers(current_model):
    async def scenario():
        simulation = SimulationService(PROFILE)
        simulation.initialize()
        control = RobotControl(hardware(connected=True))
        control.attach_simulation(simulation)
        control.start_execution("both")
        control.set_target(0, 120)
        task = asyncio.create_task(control.run())
        try:
            await asyncio.sleep(0.06)
        finally:
            control.stop_motors()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert control.esp32.request_command.called
        assert simulation.snapshot()["time"] > 0
        assert control.execution_mode == "both"

    asyncio.run(scenario())


def test_virtual_small_error_does_not_become_a_minimum_pwm_pulse():
    virtual = MotorController(
        [PID(kp=16, ki=0, kd=0, quantize_output=False)], continuous=True, pwm_min=0
    )
    assert virtual.command(0, 90, 89.8) == pytest.approx(3.2)
    physical = MotorController([PID(kp=16, ki=0, kd=0)])
    physical.reset(enabled=True)
    assert physical.command(0, 90, 88.9) == 60


@pytest.mark.parametrize("compensation", [False, True])
@pytest.mark.parametrize("targets", [[40, 90, 80], [40, 40, 40], [120, 60, 110]])
def test_tuned_defaults_settle_without_pwm_chattering(targets, compensation):
    simulation = SimulationService(PROFILE)
    simulation.initialize()
    simulation.configure({"compensation_enabled": compensation})
    simulation.start()
    configuration = {f"motor_{i}": DEFAULT_PID_GAINS.copy() for i in range(3)}
    errors, commands = [], []
    for _ in range(600):
        simulation.step(targets, configuration, 0.01)
        errors.append(np.array(targets) - simulation.engine.positions_degrees())
        commands.append(simulation.pwm.copy())
    assert not simulation.error
    tail_error = np.array(errors[-200:])
    tail_pwm = np.array(commands[-200:])
    assert np.max(np.mean(np.abs(tail_error), axis=0)) < 0.3
    assert np.max(np.ptp(tail_error, axis=0)) < 0.5
    assert np.max(np.mean(np.abs(np.diff(tail_pwm, axis=0)), axis=0)) < 0.1
    assert np.sum(tail_pwm[1:] * tail_pwm[:-1] < 0) < 6
