"""Non-blocking HTTP proxy for the ROS/MoveIt bridge."""

import asyncio
import json
import time
import urllib.error
import urllib.request

from config import MOVEIT_URL
from fastapi import APIRouter
from model_manifest import kinematic_identity
from scene_config import scene_hash

router = APIRouter(prefix="/api/moveit")
_model = None
_verified = None
_verified_until = 0
_coordinator = None


def set_coordinator(coordinator):
    global _coordinator
    _coordinator = coordinator


def set_model(model):
    global _model, _verified, _verified_until
    _model = model
    _verified = None
    _verified_until = 0


def verified_bridge(force=False):
    global _verified, _verified_until
    if not force and _verified is not None and time.monotonic() < _verified_until:
        return _verified
    result = _verify_bridge()
    _verified, _verified_until = result, time.monotonic() + (2 if result.get("ok") else 0.5)
    return result


def _verify_bridge():
    if _model is None:
        return {"ok": False, "error": "Local model unavailable"}
    health = moveit_call("/health", timeout=5)
    if not health.get("ok") or not health.get("ik_service") or not health.get("plan_service"):
        return {
            **health,
            "ok": False,
            "error": health.get("error", "ROS services are not ready yet"),
        }
    remote = moveit_call("/model", timeout=5)
    try:
        if not remote.get("ok") or kinematic_identity(remote["urdf"]) != kinematic_identity(
            _model.original_urdf
        ):
            raise ValueError(
                "MoveIt URDF differs from the local model; rebuild/update the container"
            )
        if remote.get("joint_names") != [joint.name for joint in _model.joints]:
            raise ValueError("MoveIt joint order differs from the profile")
        matrix = _model.coordinate_matrix.tolist()
        identity = [
            [float(row == column) for column in range(len(matrix))] for row in range(len(matrix))
        ]
        if remote.get("coordinate_matrix", identity) != matrix:
            raise ValueError(
                "MoveIt drive coordinates differ from the local model; update the container"
            )
        if (
            remote.get("base_frame") != _model.profile["base_link"]
            or remote.get("tip_link") != _model.profile["tip_link"]
        ):
            raise ValueError("MoveIt base/TCP frames differ from the local profile")
        if remote.get("mesh_hashes") != _model.mesh_hashes:
            raise ValueError("MoveIt meshes differ from the local model; update the container")
        expected_scene = _model.profile.get("scene", {"environment": [], "payload": None})
        if remote.get("scene_hash") != scene_hash(expected_scene):
            updated = moveit_call("/scene", expected_scene, timeout=15)
            if not updated.get("ok") or updated.get("scene_hash") != scene_hash(expected_scene):
                raise ValueError(updated.get("error", "MoveIt did not confirm the scene version"))
    except (ValueError, KeyError, TypeError) as exc:
        return {"ok": False, "error": str(exc)}
    return {**health, "model_verified": True, "model_id": _model.fingerprint}


def moveit_call(path, payload=None, timeout=30.0):
    request = urllib.request.Request(
        MOVEIT_URL + path,
        data=None if payload is None else json.dumps(payload, allow_nan=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="GET" if payload is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.URLError as exc:
        return {
            "ok": False,
            "error": f"MoveIt unavailable at {MOVEIT_URL} ({exc.reason}). "
            "Start the container with: docker compose up -d",
        }
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@router.get("/health")
async def moveit_health():
    return await asyncio.to_thread(verified_bridge, True)


@router.post("/plan")
async def moveit_plan(body: dict):
    verified = await asyncio.to_thread(verified_bridge, True)
    if not verified.get("ok"):
        return verified
    if body.get("model_id") != _model.fingerprint:
        return {"ok": False, "error": "Model version changed; reload the viewer"}
    return await asyncio.to_thread(moveit_call, "/plan", body, 30.0)


@router.post("/state")
async def moveit_state(body: dict):
    if (
        _coordinator is not None
        and _coordinator.control.owner_id is not None
        and body.get("session_id") != _coordinator.control.owner_id
    ):
        return {"ok": False, "error": "An observer connection cannot change ROS state"}
    verified = await asyncio.to_thread(verified_bridge)
    if not verified.get("ok"):
        return verified
    if body.get("model_id") != _model.fingerprint:
        return {"ok": False, "error": "Model incompatible with ROS synchronization"}
    return await asyncio.to_thread(moveit_call, "/state", body, 5.0)
