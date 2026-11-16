import math

import numpy as np
import pytest
import yaml
from scene_config import normalize_scene, scene_hash
from simulation.engine import DynamicsEngine
from simulation.model_loader import load_model
from simulation.service import SimulationService

URDF = """<robot name="scene_test"><link name="base"/>
<link name="rod"><inertial><origin xyz="0 0 -0.5"/><mass value="1"/>
<inertia ixx="0.083333" iyy="0.083333" izz="0.001" ixy="0" ixz="0" iyz="0"/></inertial>
<collision><origin xyz="0 0 -0.5"/><geometry><box size="0.04 0.04 1"/></geometry></collision></link>
<joint name="hinge" type="revolute"><parent link="base"/><child link="rod"/><axis xyz="0 1 0"/>
<limit lower="-1.5" upper="1.5" effort="10" velocity="3"/></joint></robot>"""


def profile(tmp_path, **changes):
    source = tmp_path / "robot.urdf"
    source.write_text(URDF)
    path = tmp_path / "profile.yaml"
    values = {
        "urdf": "robot.urdf",
        "base_link": "base",
        "tip_link": "rod",
        "joints": [{"name": "hinge", "min_degrees": -80, "max_degrees": 80, "initial_degrees": 0}],
    }
    values.update(changes)
    path.write_text(yaml.safe_dump(values))
    return path


def test_payload_adds_mass_gravity_and_visual_fixed_body(tmp_path):
    path = profile(tmp_path)
    original = load_model(path)
    unloaded = DynamicsEngine(original)
    unloaded.reset([30])
    path = profile(
        tmp_path, payload={"mass": 0.2, "size": [0.04, 0.04, 0.04], "position": [0, 0, -1]}
    )
    model = load_model(path)
    loaded = DynamicsEngine(model)
    loaded.reset([30])
    assert sum(loaded.model.body_mass) == pytest.approx(sum(unloaded.model.body_mass) + 0.2)
    difference = loaded.gravity_torque()[0] - unloaded.gravity_torque()[0]
    assert difference == pytest.approx(0.2 * 9.80665 * math.sin(math.pi / 6))
    assert any(link["name"] == "twin_payload" for link in model.visual_tree["links"])
    assert model.fingerprint != original.fingerprint
    assert scene_hash(model.profile["scene"]) != scene_hash(original.profile["scene"])


def test_environment_and_contacts_are_explicit_and_shared_with_visual_tree(tmp_path):
    environment = [{"name": "table", "size": [2, 2, 0.2], "position": [0, 0, -0.95]}]
    path = profile(tmp_path, environment=environment, contacts_enabled=False)
    disabled = DynamicsEngine(load_model(path))
    disabled.step([0])
    assert disabled.data.ncon == 0
    path = profile(tmp_path, environment=environment, contacts_enabled=True)
    model = load_model(path)
    enabled = DynamicsEngine(model)
    enabled.step([0])
    assert enabled.data.ncon > 0
    assert model.visual_tree["environment"] == model.profile["scene"]["environment"]


def test_contact_can_pause_without_teleporting_to_another_pose(tmp_path):
    path = profile(
        tmp_path,
        environment=[{"size": [2, 2, 0.2], "position": [0, 0, -0.95]}],
        contacts_enabled=True,
        stop_on_contact=True,
    )
    simulation = SimulationService(path)
    simulation.initialize()
    simulation.start()
    simulation.step([0], {"motor_0": {"kp": 0, "ki": 0, "kd": 0}}, 0.01)
    assert not simulation.running and "Contact" in simulation.error
    assert np.all(np.isfinite(simulation.engine.position))
    assert simulation.snapshot()["contacts_enabled"]


@pytest.mark.parametrize(
    "changes",
    [
        {"environment": [{"size": [-1, 1, 1]}]},
        {"environment": "invalid"},
        {"payload": {"mass": -1, "size": [1, 1, 1]}},
        {"contacts_enabled": "true"},
        {"stop_on_contact": True},
    ],
)
def test_invalid_scene_is_rejected(changes):
    with pytest.raises(ValueError):
        normalize_scene({"tip_link": "tool0", **changes})
