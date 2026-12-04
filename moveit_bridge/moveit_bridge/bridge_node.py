"""
Ponte HTTP <-> MoveIt.

Este nó é a única coisa que a interface web precisa conhecer do ROS.
Ele expõe um HTTP simples e, por baixo, conversa com o move_group
pelos serviços padrão do MoveIt:

    POST /plan    ->  /compute_ik  +  /plan_kinematic_path
    POST /state   ->  atualiza /joint_states (o gêmeo virtual)
    GET  /health  ->  diagnóstico

O estado do gêmeo é empurrado pela interface (POST /state) e
republicado em /joint_states, então o RViz mostra exatamente o mesmo
braço que o three.js. Quando o robô real entrar no caminho, é esta
fonte de /joint_states que muda — nada acima disso precisa mudar.
"""

import hashlib
import json
import math
import threading
import time
import xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import rclpy
from builtin_interfaces.msg import Duration
from geometry_msgs.msg import Pose
from moveit_msgs.msg import (
    AttachedCollisionObject,
    CollisionObject,
    Constraints,
    JointConstraint,
    PlanningScene,
    PositionIKRequest,
)
from moveit_msgs.srv import ApplyPlanningScene, GetMotionPlan, GetPositionIK
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import JointState
from shape_msgs.msg import SolidPrimitive

from .coordinates import JointCoordinates
from .http_api import Handler
from .validation import JOINT_LIMITS, JOINT_NAMES, ik_seeds

SERVICE_WAIT = 30.0
CALL_TIMEOUT = 10.0


class MoveItBridge(Node):
    def __init__(self):
        super().__init__("moveit_bridge")

        self.declare_parameter("http_port", 8081)
        self.declare_parameter("planning_group", "arm")
        self.declare_parameter("tip_link", "tool0")
        self.declare_parameter("base_frame", "base_link")
        self.declare_parameter("robot_description", "")
        self.robot_description = self.get_parameter("robot_description").value
        self.mesh_hashes = {}
        self.scene_hash = hashlib.sha256(
            json.dumps({"environment": [], "payload": None}, sort_keys=True).encode()
        ).hexdigest()
        self.environment_ids = set()
        if self.robot_description:
            root = ET.fromstring(self.robot_description)
            for link in root.findall("link"):
                for index, visual in enumerate(link.findall("visual")):
                    mesh = visual.find("geometry/mesh")
                    if mesh is not None:
                        filename = mesh.get("filename")
                        if filename.startswith("package://"):
                            from ament_index_python.packages import get_package_share_directory

                            package, relative = filename[10:].split("/", 1)
                            path = Path(get_package_share_directory(package)) / relative
                        else:
                            path = Path(filename.removeprefix("file://"))
                        self.mesh_hashes[f"{link.get('name')}:{index}"] = hashlib.sha256(
                            path.read_bytes()
                        ).hexdigest()
                for index, mesh in enumerate(link.findall("collision/geometry/mesh")):
                    filename = mesh.get("filename")
                    if filename.startswith("package://"):
                        from ament_index_python.packages import get_package_share_directory

                        package, relative = filename[10:].split("/", 1)
                        path = Path(get_package_share_directory(package)) / relative
                    else:
                        path = Path(filename.removeprefix("file://"))
                    self.mesh_hashes[f"{link.get('name')}:collision:{index}"] = hashlib.sha256(
                        path.read_bytes()
                    ).hexdigest()
            active = [joint for joint in root.findall("joint") if joint.get("type") != "fixed"]
            JOINT_NAMES[:] = [joint.get("name") for joint in active]
            JOINT_LIMITS.clear()
            for joint in active:
                limit = joint.find("limit")
                JOINT_LIMITS[joint.get("name")] = (
                    (-3.141593, 3.141593)
                    if joint.get("type") == "continuous"
                    else (float(limit.get("lower")), float(limit.get("upper")))
                )

        self.http_port = self.get_parameter("http_port").value
        self.coordinates = JointCoordinates(
            ET.fromstring(self.robot_description or "<robot/>"), list(JOINT_NAMES), JOINT_LIMITS
        )
        JOINT_LIMITS.update(self.coordinates.limits)
        self.group = self.get_parameter("planning_group").value
        self.tip_link = self.get_parameter("tip_link").value
        self.base_frame = self.get_parameter("base_frame").value

        callbacks = ReentrantCallbackGroup()

        self.ik_client = self.create_client(GetPositionIK, "/compute_ik", callback_group=callbacks)
        self.plan_client = self.create_client(
            GetMotionPlan, "/plan_kinematic_path", callback_group=callbacks
        )
        self.scene_client = self.create_client(
            ApplyPlanningScene, "/apply_planning_scene", callback_group=callbacks
        )

        # Estado do gêmeo virtual. A interface empurra isso.
        self.q = [0.0] * len(JOINT_NAMES)
        self.q_lock = threading.Lock()

        self.joint_pub = self.create_publisher(JointState, "/joint_states", 10)
        self.create_timer(1.0 / 30.0, self.publish_joint_states, callback_group=callbacks)

        self.get_logger().info(
            f"moveit_bridge pronto. grupo={self.group} tip={self.tip_link} http={self.http_port}"
        )

    # ------------------------------------------------------------------
    # /joint_states
    # ------------------------------------------------------------------

    def publish_joint_states(self):
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = list(JOINT_NAMES)
        with self.q_lock:
            msg.position = self.coordinates.to_urdf(self.q)
        self.joint_pub.publish(msg)

    def set_state(self, q):
        with self.q_lock:
            self.q = [float(v) for v in q]

    def get_state(self):
        with self.q_lock:
            return list(self.q)

    def set_environment(self, data):
        scene = PlanningScene()
        scene.is_diff = True
        current = set()

        def collision(name, frame, item):
            obj = CollisionObject()
            obj.id, obj.header.frame_id = name, frame
            primitive = SolidPrimitive()
            primitive.type = SolidPrimitive.BOX
            primitive.dimensions = [float(value) for value in item["size"]]
            pose = Pose()
            pose.position.x, pose.position.y, pose.position.z = map(float, item["position"])
            roll, pitch, yaw = [float(value) / 2 for value in item["rpy"]]
            cr, sr, cp, sp, cy, sy = (
                math.cos(roll),
                math.sin(roll),
                math.cos(pitch),
                math.sin(pitch),
                math.cos(yaw),
                math.sin(yaw),
            )
            pose.orientation.w = cr * cp * cy + sr * sp * sy
            pose.orientation.x = sr * cp * cy - cr * sp * sy
            pose.orientation.y = cr * sp * cy + sr * cp * sy
            pose.orientation.z = cr * cp * sy - sr * sp * cy
            obj.primitives, obj.primitive_poses = [primitive], [pose]
            obj.operation = CollisionObject.ADD
            return obj

        for item in data.get("environment", []):
            name = "twin-env-" + item["name"]
            current.add(name)
            scene.world.collision_objects.append(collision(name, self.base_frame, item))
        for name in self.environment_ids - current:
            obj = CollisionObject()
            obj.id, obj.operation = name, CollisionObject.REMOVE
            scene.world.collision_objects.append(obj)
        payload = data.get("payload")
        attached = AttachedCollisionObject()
        attached.link_name = payload["link"] if payload else self.tip_link
        if payload:
            attached.object = collision("twin-payload", attached.link_name, payload)
            attached.touch_links = [attached.link_name]
            if self.robot_description:
                root = ET.fromstring(self.robot_description)
                cursor = attached.link_name
                while True:
                    joint = next(
                        (
                            item
                            for item in root.findall("joint")
                            if item.find("child").get("link") == cursor
                            and item.get("type") == "fixed"
                        ),
                        None,
                    )
                    if joint is None:
                        break
                    cursor = joint.find("parent").get("link")
                    attached.touch_links.append(cursor)
        else:
            attached.object.id, attached.object.operation = "twin-payload", CollisionObject.REMOVE
        scene.robot_state.is_diff = True
        scene.robot_state.attached_collision_objects = [attached]
        request = ApplyPlanningScene.Request()
        request.scene = scene
        response = self.call(self.scene_client, request)
        if response is None or not response.success:
            raise RuntimeError("MoveIt did not confirm the environment/payload scene")
        if not payload:
            # Detaching an object can return it to the world. Remove it in a
            # second diff, after detachment, so a cleared payload is truly gone.
            cleanup = ApplyPlanningScene.Request()
            cleanup.scene.is_diff = True
            cleanup.scene.robot_state.is_diff = True
            removed = CollisionObject()
            removed.id, removed.operation = "twin-payload", CollisionObject.REMOVE
            cleanup.scene.world.collision_objects = [removed]
            confirmed = self.call(self.scene_client, cleanup)
            if confirmed is None or not confirmed.success:
                raise RuntimeError("MoveIt did not confirm payload removal")
        self.environment_ids = current
        self.scene_hash = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        return {"ok": True, "scene_hash": self.scene_hash}

    # ------------------------------------------------------------------
    # Chamada de serviço bloqueante (o executor gira em outra thread)
    # ------------------------------------------------------------------

    def call(self, client, request, timeout=CALL_TIMEOUT):
        if not client.service_is_ready():
            if not client.wait_for_service(timeout_sec=SERVICE_WAIT):
                raise RuntimeError(f"Service {client.srv_name} unavailable")

        future = client.call_async(request)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if future.done():
                return future.result()
            time.sleep(0.005)

        future.cancel()
        raise RuntimeError(f"Service timeout: {client.srv_name}")

    # ------------------------------------------------------------------
    # IK: posição do TCP -> ângulos de junta
    # ------------------------------------------------------------------

    def compute_ik(self, xyz, seed, limits=None, hint=None):
        """
        O KDL resolve dentro dos limites do URDF, não dos operacionais
        definidos na interface. Como um braço de 3 GDL costuma ter mais
        de uma solução para o mesmo ponto, uma solução fora da faixa
        não significa que o ponto seja inalcançável: vale tentar de
        novo a partir de outras sementes dentro da faixa.
        """
        attempts = ik_seeds(xyz, seed, limits, hint)

        last_error = None

        for attempt in attempts:
            try:
                solution = self._compute_ik_once(xyz, attempt)
            except RuntimeError as exc:
                last_error = exc
                continue

            if not limits or self._within(solution, limits):
                return solution

            last_error = RuntimeError("IK solution is outside the configured limits")

        raise last_error or RuntimeError("IK failed")

    @staticmethod
    def _within(q, limits, tolerance=1e-4):
        return all(
            float(lo) - tolerance <= value <= float(hi) + tolerance
            for value, (lo, hi) in zip(q, limits, strict=True)
        )

    def _compute_ik_once(self, xyz, seed):
        request = GetPositionIK.Request()

        ik = PositionIKRequest()
        ik.group_name = self.group
        ik.ik_link_name = self.tip_link
        ik.avoid_collisions = True

        ik.robot_state.joint_state.name = list(JOINT_NAMES)
        ik.robot_state.joint_state.position = self.coordinates.to_urdf(seed)
        ik.robot_state.is_diff = False

        ik.pose_stamped.header.frame_id = self.base_frame
        ik.pose_stamped.pose.position.x = float(xyz[0])
        ik.pose_stamped.pose.position.y = float(xyz[1])
        ik.pose_stamped.pose.position.z = float(xyz[2])
        # Com position_only_ik a orientação é ignorada, mas o
        # quaternion precisa ser válido.
        ik.pose_stamped.pose.orientation.w = 1.0

        ik.timeout = Duration(sec=0, nanosec=200_000_000)

        request.ik_request = ik

        response = self.call(self.ik_client, request)

        if response is None or response.error_code.val != 1:
            if response is None:
                raise RuntimeError("No IK response from move_group")

            code = response.error_code.val

            # -31 = NO_IK_SOLUTION. Em um braço de 3 GDL isso quase
            # sempre significa ponto fora do alcance, não um bug.
            if code == -31:
                raise RuntimeError("Point outside the arm workspace")

            raise RuntimeError(f"IK failed (error_code={code})")

        solution = response.solution.joint_state
        index = {name: i for i, name in enumerate(solution.name)}

        missing = [n for n in JOINT_NAMES if n not in index]
        if missing:
            raise RuntimeError(f"IK did not return joints {missing}")

        return self.coordinates.from_urdf([float(solution.position[index[n]]) for n in JOINT_NAMES])

    # ------------------------------------------------------------------
    # Planejamento: start + goal em juntas -> trajetória
    # ------------------------------------------------------------------

    def plan(self, start, goal, velocity_scale=0.3, acceleration_scale=0.3, limits=None):
        request = GetMotionPlan.Request()
        mpr = request.motion_plan_request

        mpr.group_name = self.group
        mpr.num_planning_attempts = 10
        mpr.allowed_planning_time = 2.0
        mpr.max_velocity_scaling_factor = float(velocity_scale)
        mpr.max_acceleration_scaling_factor = float(acceleration_scale)

        mpr.start_state.joint_state.name = list(JOINT_NAMES)
        mpr.start_state.joint_state.position = self.coordinates.to_urdf(start)
        mpr.start_state.is_diff = False

        constraints = Constraints()
        constraints.name = "goal"
        for name, value in zip(JOINT_NAMES, self.coordinates.to_urdf(goal), strict=True):
            jc = JointConstraint()
            jc.joint_name = name
            jc.position = float(value)
            jc.tolerance_above = 0.01
            jc.tolerance_below = 0.01
            jc.weight = 1.0
            constraints.joint_constraints.append(jc)

        mpr.goal_constraints = [constraints]

        # Limites operacionais definidos na interface. Sem isto o
        # planejador usa só os limites do URDF e a trajetória pode sair
        # da faixa escolhida — prender apenas o alvo não basta, porque
        # o caminho até ele também precisa respeitá-la.
        if limits:
            path = Constraints()
            path.name = "limites"

            for name, pair in zip(
                JOINT_NAMES, self.coordinates.relative_limits(limits), strict=True
            ):
                low, high = float(pair[0]), float(pair[1])

                jc = JointConstraint()
                jc.joint_name = name
                jc.position = (low + high) / 2.0
                jc.tolerance_above = (high - low) / 2.0
                jc.tolerance_below = (high - low) / 2.0
                jc.weight = 1.0
                path.joint_constraints.append(jc)

            if self.coordinates.coupled:
                from moveit_msgs.msg import OrientationConstraint

                orientation = OrientationConstraint()
                orientation.header.frame_id = self.coordinates.reference_link
                orientation.link_name = self.coordinates.orientation_link
                middle = (limits[2][0] + limits[2][1]) / 2
                axis = np.array([-4e-6, 1.0, 0.0])
                axis /= np.linalg.norm(axis)
                vector = axis * math.sin(-middle / 2)
                orientation.orientation.x, orientation.orientation.y, orientation.orientation.z = (
                    map(float, vector)
                )
                orientation.orientation.w = math.cos(middle / 2)
                orientation.absolute_x_axis_tolerance = 0.001
                orientation.absolute_y_axis_tolerance = (limits[2][1] - limits[2][0]) / 2 + 1e-5
                orientation.absolute_z_axis_tolerance = 0.001
                orientation.parameterization = 1
                orientation.weight = 1.0
                path.orientation_constraints.append(orientation)
            mpr.path_constraints = path

        response = self.call(self.plan_client, request)

        if response is None:
            raise RuntimeError("No planning response")

        result = response.motion_plan_response

        if result.error_code.val != 1:
            raise RuntimeError(f"Planning failed (error_code={result.error_code.val})")

        trajectory = result.trajectory.joint_trajectory
        index = {name: i for i, name in enumerate(trajectory.joint_names)}

        points = []
        for point in trajectory.points:
            t = point.time_from_start.sec + point.time_from_start.nanosec * 1e-9
            points.append(
                {
                    "t": t,
                    "q": self.coordinates.from_urdf(
                        [float(point.positions[index[n]]) for n in JOINT_NAMES]
                    ),
                }
            )

        if limits and any(not self._within(point["q"], limits) for point in points):
            raise RuntimeError("Planned path exceeds independent drive limits")
        self.coordinates.retime(points, velocity_scale, acceleration_scale)
        return {
            "joint_names": list(JOINT_NAMES),
            "points": points,
            "planning_time": float(result.planning_time),
        }


# ----------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------


def main():
    rclpy.init()

    bridge = MoveItBridge()
    Handler.bridge = bridge

    executor = MultiThreadedExecutor()
    executor.add_node(bridge)

    spin_thread = threading.Thread(target=executor.spin, daemon=True)
    spin_thread.start()

    server = ThreadingHTTPServer(("0.0.0.0", bridge.http_port), Handler)
    bridge.get_logger().info(f"HTTP ouvindo em 0.0.0.0:{bridge.http_port}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        executor.shutdown()
        bridge.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
