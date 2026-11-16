"""Verify identity, scene/payload sync and planning against an actual ROS bridge.

No hardware or trajectory execution is used. Point MOVEIT_URL to an isolated
test bridge before running this integration check.
"""

import json
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import moveit_api
from simulation.engine import DynamicsEngine
from simulation.model_loader import load_model


def main():
    profile_path = Path(__file__).resolve().parents[1] / "robot_profile.yaml"
    original = load_model(profile_path)
    moveit_api.set_model(original)
    readiness = moveit_api.verified_bridge(True)
    if not readiness.get("ok"):
        raise RuntimeError(readiness)
    try:
        with tempfile.TemporaryDirectory(prefix="twin-scene-check-") as directory:
            profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
            profile["urdf"] = str((profile_path.parent / profile["urdf"]).resolve())
            profile["packages"] = {
                name: str((profile_path.parent / value).resolve())
                for name, value in profile["packages"].items()
            }
            profile["environment"] = [
                {"name": "integration-obstacle", "size": [0.1, 0.1, 0.1], "position": [2, 2, 2]}
            ]
            profile["payload"] = {"mass": 0.05, "size": [0.02, 0.02, 0.02]}
            path = Path(directory) / "profile.yaml"
            path.write_text(yaml.safe_dump(profile), encoding="utf-8")
            loaded = load_model(path)
            mass_delta = sum(DynamicsEngine(loaded).model.body_mass) - sum(
                DynamicsEngine(original).model.body_mass
            )
            assert abs(mass_delta - 0.05) < 1e-8
            moveit_api.set_model(loaded)
            scene = moveit_api.verified_bridge(True)
            if not scene.get("ok"):
                raise RuntimeError(scene)
        moveit_api.set_model(original)
        restored = moveit_api.verified_bridge(True)
        if not restored.get("ok"):
            raise RuntimeError(restored)
        plan = moveit_api.moveit_call(
            "/plan",
            {
                "start": [0, 0.5, 0],
                "goal": {"type": "joint", "q": [0.2, 0.8, 0.1]},
                "limits": [joint.limits for joint in original.joints],
                "velocity_scale": 0.3,
                "acceleration_scale": 0.3,
            },
        )
        if not plan.get("ok") or not plan.get("points"):
            raise RuntimeError(plan)
        target = [0.1, 0.4, -0.2]
        xyz = original.link_transforms(target)[original.profile["tip_link"]][:3, 3].tolist()
        pose_plan = moveit_api.moveit_call(
            "/plan",
            {
                "start": [0, 0.5, 0],
                "goal": {"type": "pose", "xyz": xyz},
                "seed": target,
                "limits": [joint.limits for joint in original.joints],
                "velocity_scale": 0.3,
                "acceleration_scale": 0.3,
            },
        )
        if not pose_plan.get("ok") or not pose_plan.get("points"):
            raise RuntimeError(pose_plan)
        end = original.link_transforms(pose_plan["points"][-1]["q"])[original.profile["tip_link"]][
            :3, 3
        ]
        assert sum((float(a) - b) ** 2 for a, b in zip(end, xyz, strict=True)) ** 0.5 < 0.005
        print(
            json.dumps(
                {
                    "ok": True,
                    "identity_verified": True,
                    "scene_and_payload_synchronized": True,
                    "payload_mass_delta_kg": mass_delta,
                    "planned_points": len(plan["points"]),
                    "ik_and_belt_coordinates_verified": True,
                },
                indent=2,
            )
        )
    finally:
        moveit_api.set_model(original)
        moveit_api.verified_bridge(True)


if __name__ == "__main__":
    main()
