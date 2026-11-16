"""Readiness smoke check against an actual ROS/MoveIt container."""

import json
import os
import time
import urllib.request

URL = os.getenv("MOVEIT_BRIDGE_TEST_URL", "http://localhost:8081")

for _attempt in range(120):
    try:
        with urllib.request.urlopen(URL + "/health", timeout=3) as response:
            health = json.load(response)
        if health.get("ok") and health.get("ik_service") and health.get("plan_service"):
            with urllib.request.urlopen(URL + "/model", timeout=3) as response:
                model = json.load(response)
            assert (
                model["ok"]
                and model["urdf"]
                and isinstance(model["mesh_hashes"], dict)
                and model["scene_hash"]
            )
            print("ROS bridge and services ready; model and mesh identity exported")
            break
    except OSError:
        pass
    time.sleep(2)
else:
    raise RuntimeError("MoveIt did not become ready")
