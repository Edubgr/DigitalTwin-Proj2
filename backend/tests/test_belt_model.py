"""Direct joint drives share serial coordinates across dynamics and MoveIt."""

import math
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco
import numpy as np
import pytest
from moveit_bridge.coordinates import JointCoordinates
from simulation.engine import DynamicsEngine
from simulation.model_loader import load_model

PROFILE = Path(__file__).resolve().parents[1] / "robot_profile.yaml"


@pytest.fixture(scope="module")
def belt_model():
    return load_model(PROFILE)


def test_default_model_uses_new_geometry_and_preserves_drive_ids(belt_model):
    assert belt_model.name == "FinalURDF Direct Drive"
    assert all(joint.min_degrees == 0 and joint.max_degrees == 270 for joint in belt_model.joints)
    assert all(joint.zero_degrees == 135 for joint in belt_model.joints)
    for joint in belt_model.joints:
        assert sorted([joint.to_radians(0), joint.to_radians(270)]) == pytest.approx([-3 * math.pi / 4, 3 * math.pi / 4])
    assert [joint.name for joint in belt_model.joints] == ["revbase", "revlink1", "relink2"]
    assert all("FinalURDF_description" in name for name in belt_model.asset_catalog)
    assert len(belt_model.mesh_hashes) == 10
    assert belt_model.visual_tree["coordinate_matrix"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    root = ET.fromstring(belt_model.original_urdf)
    joints = [root.find(f"joint[@name='{joint.name}']") for joint in belt_model.joints]
    assert all(joint.get("type") == "revolute" for joint in joints)
    assert all(joint.find("limit").attrib == joints[0].find("limit").attrib for joint in joints)


def test_direct_drive_forearm_follows_shoulder(belt_model):
    engine = DynamicsEngine(belt_model)
    engine.reset([90, 30, 110])
    first_orientation = engine.data.body("link3_1").xmat.copy()
    first_position = engine.data.body("link3_1").xpos.copy()
    engine.reset([90, 150, 110])
    assert not np.allclose(engine.data.body("link3_1").xmat, first_orientation)
    assert np.linalg.norm(engine.data.body("link3_1").xpos - first_position) > 0.1
    engine.reset([90, 150, 140])
    assert not np.allclose(engine.data.body("link3_1").xmat, first_orientation)


def test_motor_encoder_roundtrip_and_ros_coordinates_agree(belt_model):
    names = [joint.name for joint in belt_model.joints]
    bridge = JointCoordinates(
        ET.fromstring(belt_model.original_urdf), names, dict.fromkeys(names, [-math.pi, math.pi])
    )
    for degrees in ([20, 30, 40], [90, 90, 80], [160, 150, 150]):
        independent = [
            joint.to_radians(value) for joint, value in zip(belt_model.joints, degrees, strict=True)
        ]
        relative = belt_model.to_urdf(independent)
        np.testing.assert_allclose(relative, bridge.to_urdf(independent), atol=1e-12)
        np.testing.assert_allclose(bridge.from_urdf(relative), independent, atol=1e-12)
        restored = [
            joint.to_degrees(value)
            for joint, value in zip(belt_model.joints, belt_model.from_urdf(relative), strict=True)
        ]
        np.testing.assert_allclose(restored, degrees, atol=1e-10)


def test_belt_torque_projection_preserves_power_and_rotor_inertia(belt_model):
    velocity = np.array([0.2, -0.3, 0.5])
    torque = np.array([0.1, 0.2, -0.4])
    relative_velocity = belt_model.to_urdf(velocity)
    relative_torque = belt_model.coordinate_inverse.T @ torque
    assert relative_torque @ relative_velocity == pytest.approx(torque @ velocity)
    engine = DynamicsEngine(belt_model)
    with_rotors = np.zeros((3, 3))
    mujoco.mj_fullM(engine.model, engine.data, with_rotors)
    engine.model.dof_armature[engine.v_indices] = 0
    mujoco.mj_forward(engine.model, engine.data)
    without_rotors = np.zeros((3, 3))
    mujoco.mj_fullM(engine.model, engine.data, without_rotors)
    expected = (
        belt_model.coordinate_inverse.T
        @ np.diag([joint.rotor_inertia for joint in belt_model.joints])
        @ belt_model.coordinate_inverse
    )
    np.testing.assert_allclose(with_rotors - without_rotors, expected, atol=1e-12)


@pytest.mark.parametrize("degrees", [[30, 45, 60], [90, 90, 80], [140, 120, 140]])
def test_native_geometry_matches_forward_kinematics(belt_model, degrees):
    engine = DynamicsEngine(belt_model)
    engine.reset(degrees)
    poses = belt_model.link_transforms(engine.position)
    for name in ("link1_1", "link2_1", "link3_1"):
        np.testing.assert_allclose(engine.data.body(name).xpos, poses[name][:3, 3], atol=1e-10)
        np.testing.assert_allclose(
            engine.data.body(name).xmat.reshape(3, 3), poses[name][:3, :3], atol=1e-10
        )


def test_operational_stop_limits_absolute_drive_not_relative_elbow(belt_model):
    engine = DynamicsEngine(belt_model)
    engine.set_gravity(False)
    independent = np.array([0, 0.5, belt_model.joints[2].limits[1] + 0.2])
    engine.data.qpos[engine.q_indices] = belt_model.to_urdf(independent)
    engine.step(np.zeros(3))
    assert engine.position[2] <= belt_model.joints[2].limits[1] + 1e-9
    assert engine.position[1] == pytest.approx(0.5, abs=0.01)


def test_retiming_checks_independent_motor_rates():
    points = [
        {"t": 0, "q": [0, 0, 0]},
        {"t": 0.1, "q": [0, 0.2, -0.2]},
        {"t": 0.2, "q": [0, 0.1, 0]},
    ]
    JointCoordinates.retime(points, 0.5, 0.5)
    previous = None
    previous_dt = None
    for left, right in zip(points, points[1:], strict=False):
        dt = right["t"] - left["t"]
        velocity = (np.array(right["q"]) - left["q"]) / dt
        assert np.max(np.abs(velocity)) <= 0.5 + 1e-9
        if previous is not None:
            assert np.max(np.abs((velocity - previous) / ((dt + previous_dt) / 2))) <= 1 + 1e-9
        previous, previous_dt = velocity, dt
