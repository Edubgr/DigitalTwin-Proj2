import xml.etree.ElementTree as ET
from pathlib import Path

import moveit_api
import pytest
from scene_config import scene_hash
from simulation.model_loader import load_model


@pytest.fixture
def model():
    model = load_model(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
    moveit_api.set_model(model)
    yield model
    moveit_api.set_model(None)


def replies(model):
    return {
        "ok": True,
        "urdf": model.original_urdf,
        "joint_names": [joint.name for joint in model.joints],
        "mesh_hashes": model.mesh_hashes,
        "base_frame": model.profile["base_link"],
        "tip_link": model.profile["tip_link"],
        "scene_hash": scene_hash(model.profile["scene"]),
        "coordinate_matrix": model.coordinate_matrix.tolist(),
    }


@pytest.mark.parametrize("fault", ["urdf", "mesh", "names", "frame", "readiness", "coordinates"])
def test_plan_readiness_rejects_mismatched_identity(model, monkeypatch, fault):
    remote = replies(model)
    if fault == "urdf":
        root = ET.fromstring(remote["urdf"])
        origin = root.find("joint[@name='revbase']/origin")
        xyz = [float(value) for value in origin.get("xyz").split()]
        xyz[2] += 0.1
        origin.set("xyz", " ".join(map(str, xyz)))
        remote["urdf"] = ET.tostring(root, encoding="unicode")
    elif fault == "mesh":
        remote["mesh_hashes"] = {"changed": "wrong"}
    elif fault == "names":
        remote["joint_names"] = list(reversed(remote["joint_names"]))
    elif fault == "frame":
        remote["tip_link"] = "missing_tcp"
    elif fault == "coordinates":
        remote["coordinate_matrix"][2][1] += 0.1

    def call(path, *args, **kwargs):
        return (
            {"ok": True, "ik_service": fault != "readiness", "plan_service": True}
            if path == "/health"
            else remote
        )

    monkeypatch.setattr(moveit_api, "moveit_call", call)
    assert not moveit_api.verified_bridge(True)["ok"]


def test_scene_is_synchronized_and_confirmed_before_plan(model, monkeypatch):
    remote = replies(model)
    remote["scene_hash"] = "old-scene"
    calls = []

    def call(path, payload=None, **kwargs):
        calls.append(path)
        if path == "/health":
            return {"ok": True, "ik_service": True, "plan_service": True}
        if path == "/scene":
            return {"ok": True, "scene_hash": scene_hash(payload)}
        return remote

    monkeypatch.setattr(moveit_api, "moveit_call", call)
    assert moveit_api.verified_bridge(True)["model_verified"]
    assert "/scene" in calls
