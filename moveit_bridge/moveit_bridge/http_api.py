"""HTTP adapter for the MoveIt planning node (no ROS imports)."""

import json
from http.server import BaseHTTPRequestHandler

from .validation import (
    JOINT_LIMITS,
    JOINT_NAMES,
    clamp_to_limits,
    scaling_factor,
    validate_limits,
    vector,
)


class Handler(BaseHTTPRequestHandler):
    bridge = None

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        if self.path == "/health":
            ready = (
                self.bridge.ik_client.service_is_ready()
                and self.bridge.plan_client.service_is_ready()
            )
            self._send(
                200,
                {
                    "ok": ready,
                    "ik_service": self.bridge.ik_client.service_is_ready(),
                    "plan_service": self.bridge.plan_client.service_is_ready(),
                    "joint_names": JOINT_NAMES,
                    "limits": JOINT_LIMITS,
                    "q": self.bridge.get_state(),
                },
            )
            return

        if self.path == "/model":
            self._send(
                200,
                {
                    "ok": bool(self.bridge.robot_description),
                    "urdf": self.bridge.robot_description,
                    "joint_names": JOINT_NAMES,
                    "mesh_hashes": self.bridge.mesh_hashes,
                    "scene_hash": self.bridge.scene_hash,
                    "base_frame": self.bridge.base_frame,
                    "tip_link": self.bridge.tip_link,
                    "coordinate_matrix": self.bridge.coordinates.matrix.tolist(),
                },
            )
            return

        if self.path == "/state":
            self._send(200, {"ok": True, "q": self.bridge.get_state()})
            return

        self._send(404, {"ok": False, "error": "Unknown route"})

    def do_POST(self):
        try:
            body = self._body()
            if not isinstance(body, dict):
                raise ValueError("The message must be a JSON object")
        except Exception as exc:
            self._send(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
            return

        try:
            if self.path == "/scene":
                self._send(200, self.bridge.set_environment(body))
                return
            if self.path == "/state":
                q = body.get("q")
                if not isinstance(q, list) or len(q) != len(JOINT_NAMES):
                    raise ValueError("espera-se q com 3 valores em radianos")
                self.bridge.set_state(clamp_to_limits(q))
                self._send(200, {"ok": True, "q": self.bridge.get_state()})
                return

            if self.path == "/plan":
                self._send(200, self._plan(body))
                return

            self._send(404, {"ok": False, "error": "Unknown route"})

        except Exception as exc:
            self._send(200, {"ok": False, "error": str(exc)})

    def _plan(self, body):
        start = body.get("start")
        if not isinstance(start, list) or len(start) != len(JOINT_NAMES):
            start = self.bridge.get_state()
        start = clamp_to_limits(start)

        limits = validate_limits(body.get("limits")) or list(JOINT_LIMITS.values())

        goal = body.get("goal") or {}
        if not isinstance(goal, dict):
            raise ValueError("goal must be an object")
        goal_type = goal.get("type", "joint")

        if goal_type == "joint":
            q_goal = goal.get("q")
            if not isinstance(q_goal, list) or len(q_goal) != len(JOINT_NAMES):
                raise ValueError("A joint goal requires q with 3 values")
            q_goal = clamp_to_limits(q_goal)
            ik_used = False

        elif goal_type == "pose":
            xyz = goal.get("xyz")
            if not isinstance(xyz, list) or len(xyz) != 3:
                raise ValueError("A pose goal requires xyz with 3 values")
            seed = body.get("seed")
            q_goal = self.bridge.compute_ik(
                vector(xyz, "xyz"),
                start,
                limits,
                None if seed is None else vector(seed, "seed"),
            )
            ik_used = True

        else:
            raise ValueError(f"Unknown goal.type: {goal_type}")

        if limits and not all(
            low <= value <= high for value, (low, high) in zip(q_goal, limits, strict=True)
        ):
            raise ValueError("Target outside operating limits")

        plan = self.bridge.plan(
            start,
            q_goal,
            velocity_scale=scaling_factor(body.get("velocity_scale", 0.3)),
            acceleration_scale=scaling_factor(body.get("acceleration_scale", 0.3)),
            limits=limits,
        )

        plan["ok"] = True
        plan["ik_used"] = ik_used
        plan["start"] = start
        plan["goal_q"] = q_goal
        return plan
