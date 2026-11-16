"""Portable profile/Xacro loader. Physics comes from URDF, not mesh geometry."""

import hashlib
import json
import math
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
from model_manifest import kinematic_identity, visual_manifest
from pid_config import finite_number
from scene_config import normalize_scene, scene_hash, with_payload


@dataclass(frozen=True)
class JointProfile:
    name: str
    zero_degrees: float
    direction: float
    initial_degrees: float
    min_degrees: float
    max_degrees: float
    stall_torque: float
    no_load_speed: float
    viscous_friction: float
    coulomb_friction: float
    rotor_inertia: float
    deadzone_pwm: float
    adc_at_min: float = 4095
    adc_at_max: float = 0
    max_velocity: float = 1.0
    max_acceleration: float = 2.0

    def to_radians(self, degrees):
        return self.direction * math.radians(degrees - self.zero_degrees)

    def to_degrees(self, radians):
        return self.zero_degrees + self.direction * math.degrees(radians)

    def adc_to_degrees(self, adc):
        fraction = (adc - self.adc_at_min) / (self.adc_at_max - self.adc_at_min)
        return self.min_degrees + fraction * (self.max_degrees - self.min_degrees)

    @property
    def limits(self):
        return sorted((self.to_radians(self.min_degrees), self.to_radians(self.max_degrees)))


@dataclass
class RobotModel:
    name: str
    fingerprint: str
    urdf: str
    joints: list[JointProfile]
    gravity: list[float]
    timestep: float
    calibrated: bool
    original_urdf: str = ""
    profile: dict = None
    packages: dict = None
    source_directory: Path = None
    assets: dict = None
    mesh_hashes: dict = None
    visual_tree: dict = None
    asset_bytes: dict = None
    asset_catalog: dict = None
    coordinate_matrix: np.ndarray = None
    coordinate_inverse: np.ndarray = None

    def __post_init__(self):
        if self.coordinate_matrix is None:
            self.coordinate_matrix = np.eye(len(self.joints))
        self.coordinate_inverse = np.linalg.inv(self.coordinate_matrix)

    def to_urdf(self, angles):
        return self.coordinate_matrix @ np.asarray(angles, dtype=float)

    def from_urdf(self, angles):
        return self.coordinate_inverse @ np.asarray(angles, dtype=float)

    def link_transforms(self, angles):
        """Forward kinematics in the base frame, including fixed TCP/payload links."""

        def rotation(axis, angle):
            axis = np.asarray(axis, dtype=float)
            axis /= np.linalg.norm(axis)
            x, y, z = axis
            skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
            return np.eye(3) + math.sin(angle) * skew + (1 - math.cos(angle)) * (skew @ skew)

        values = dict(zip([joint.name for joint in self.joints], self.to_urdf(angles), strict=True))
        poses = {self.profile["base_link"]: np.eye(4)}
        pending = list(self.visual_tree["joints"])
        while pending:
            ready = [joint for joint in pending if joint["parent"] in poses]
            if not ready:
                raise ValueError("Disconnected URDF joint tree")
            for joint in ready:
                pose = np.eye(4)
                roll, pitch, yaw = joint["rpy"]
                pose[:3, :3] = (
                    rotation([0, 0, 1], yaw)
                    @ rotation([0, 1, 0], pitch)
                    @ rotation([1, 0, 0], roll)
                    @ rotation(joint["axis"], values.get(joint["name"], 0))
                )
                pose[:3, 3] = joint["xyz"]
                poses[joint["child"]] = poses[joint["parent"]] @ pose
                pending.remove(joint)
        return poses

    def metadata(self):
        return {
            "name": self.name,
            "fingerprint": self.fingerprint,
            "actuators_calibrated": self.calibrated,
            "sensors_calibrated": bool(
                self.profile and self.profile.get("sensors_calibrated", False)
            ),
            "physics_timestep": self.timestep,
            "coordinate_matrix": self.coordinate_matrix.tolist(),
            "coordinate_convention": "independent_drive_radians",
            "kinematic_hash": kinematic_identity(self.original_urdf)
            if self.original_urdf
            else None,
            "mesh_hashes": self.mesh_hashes,
            "scene_hash": scene_hash(
                self.profile.get("scene", {"environment": [], "payload": None})
            )
            if self.profile
            else None,
            "payload": self.profile.get("scene", {}).get("payload") if self.profile else None,
            "joints": [
                {
                    "name": joint.name,
                    "min": joint.min_degrees,
                    "max": joint.max_degrees,
                    "initial": joint.initial_degrees,
                    "zero_degrees": joint.zero_degrees,
                    "direction": joint.direction,
                    "adc_at_min": joint.adc_at_min,
                    "adc_at_max": joint.adc_at_max,
                    "max_velocity": joint.max_velocity,
                    "max_acceleration": joint.max_acceleration,
                }
                for joint in self.joints
            ],
        }


def _joint_profile(values):
    defaults = {
        "zero_degrees": 0,
        "direction": 1,
        "initial_degrees": 0,
        "min_degrees": 0,
        "max_degrees": 180,
        "stall_torque": 1,
        "no_load_speed": 3,
        "viscous_friction": 0,
        "coulomb_friction": 0,
        "rotor_inertia": 0,
        "deadzone_pwm": 0,
        "adc_at_min": 4095,
        "adc_at_max": 0,
        "max_velocity": 1,
        "max_acceleration": 2,
    }
    joint = JointProfile(
        name=str(values["name"]),
        **{key: finite_number(values.get(key, default)) for key, default in defaults.items()},
    )
    if joint.direction not in (-1, 1) or not joint.min_degrees < joint.max_degrees:
        raise ValueError(f"Invalid conversion or limits: {joint.name}")
    if not joint.min_degrees <= joint.initial_degrees <= joint.max_degrees:
        raise ValueError(f"Initial position outside limits: {joint.name}")
    if joint.stall_torque <= 0 or joint.no_load_speed <= 0:
        raise ValueError(f"Invalid motor: {joint.name}")
    if min(joint.viscous_friction, joint.coulomb_friction, joint.rotor_inertia) < 0:
        raise ValueError(f"Negative friction or inertia: {joint.name}")
    if not 0 <= joint.deadzone_pwm < 255:
        raise ValueError(f"Invalid dead zone: {joint.name}")
    if (
        joint.adc_at_min == joint.adc_at_max
        or not 0 <= joint.adc_at_min <= 4095
        or not 0 <= joint.adc_at_max <= 4095
    ):
        raise ValueError(f"Invalid ADC calibration: {joint.name}")
    if min(joint.max_velocity, joint.max_acceleration) <= 0:
        raise ValueError(f"Invalid dynamic limits: {joint.name}")
    return joint


def _validate_inertias(root):
    for link in root.findall("link"):
        inertial = link.find("inertial")
        if inertial is None:
            continue  # Massless fixed frames, such as tool0, are allowed.
        mass = finite_number(inertial.find("mass").get("value"))
        inertia = inertial.find("inertia")
        xx, yy, zz, xy, xz, yz = [
            finite_number(inertia.get(key, 0)) for key in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")
        ]
        eigenvalues = np.linalg.eigvalsh([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
        if mass <= 0 or eigenvalues[0] <= 0 or eigenvalues[2] > sum(eigenvalues[:2]) + 1e-10:
            raise ValueError(f"Physically invalid mass or inertia: {link.get('name')}")


def load_model(profile_path):
    path = Path(profile_path).resolve()
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    source = (path.parent / profile["urdf"]).resolve()
    packages = {
        name: str((path.parent / value).resolve())
        for name, value in profile.get("packages", {}).items()
    }
    if source.suffix == ".xacro":
        result = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).with_name("xacro_expand.py")),
                str(source),
                json.dumps(packages),
                json.dumps(profile.get("xacro_arguments", {})),
            ],
            capture_output=True,
            timeout=30,
            check=False,
        )
        if result.returncode:
            raise ValueError("Xacro error: " + result.stderr.decode("utf-8", errors="replace"))
        xml = result.stdout.decode("utf-8")
    else:
        xml = source.read_text(encoding="utf-8")
    root = ET.fromstring(xml)
    if root.tag != "robot":
        raise ValueError("The model must be a URDF <robot>")
    link_names = {link.get("name") for link in root.findall("link")}
    leaves = link_names - {joint.find("parent").get("link") for joint in root.findall("joint")}
    profile.setdefault("tip_link", "tool0" if "tool0" in link_names else sorted(leaves)[-1])
    profile["scene"] = normalize_scene(profile)
    root = ET.fromstring(with_payload(xml, profile["scene"]))
    joints = [_joint_profile(values) for values in profile["joints"]]
    names = [joint.name for joint in joints]
    coordinates = root.find("twin_coordinates")
    matrix = np.eye(len(joints))
    if coordinates is not None:
        if coordinates.get("joints", "").split() != names:
            raise ValueError("Coordinate mapping joint order differs from the profile")
        matrix = np.array([finite_number(value) for value in coordinates.get("matrix", "").split()])
        if matrix.size != len(joints) ** 2:
            raise ValueError("Invalid coordinate matrix size")
        matrix = matrix.reshape((len(joints), len(joints)))
        if abs(np.linalg.det(matrix)) < 1e-9:
            raise ValueError("Coordinate matrix must be invertible")
    independent_limits = np.array([joint.limits for joint in joints])
    relative_limits = np.column_stack(
        (
            np.maximum(matrix, 0) @ independent_limits[:, 0]
            + np.minimum(matrix, 0) @ independent_limits[:, 1],
            np.maximum(matrix, 0) @ independent_limits[:, 1]
            + np.minimum(matrix, 0) @ independent_limits[:, 0],
        )
    )
    active = {
        joint.get("name"): joint for joint in root.findall("joint") if joint.get("type") != "fixed"
    }
    if not joints or len(set(names)) != len(names) or set(names) != set(active):
        raise ValueError("The profile must map each active URDF joint exactly once")
    children = {joint.find("child").get("link") for joint in root.findall("joint")}
    roots = {link.get("name") for link in root.findall("link")} - children
    if roots != {profile["base_link"]}:
        raise ValueError("base_link must identify the only fixed root of the URDF")
    _validate_inertias(root)
    # The dynamic-only model retains exact inertias/transforms, without STL or contacts.
    for child in list(root):
        if child.tag not in ("link", "joint"):
            root.remove(child)
    for link in root.findall("link"):
        for child in list(link):
            if child.tag != "inertial" and not (
                profile.get("contacts_enabled", False) and child.tag == "collision"
            ):
                link.remove(child)
        for mesh in link.findall("collision/geometry/mesh"):
            filename = mesh.get("filename", "")
            if filename.startswith("package://"):
                package, relative = filename[10:].split("/", 1)
                mesh.set("filename", str(Path(packages[package]) / relative))
            else:
                mesh.set("filename", filename.removeprefix("file://"))
    for index, joint in enumerate(joints):
        element = active[joint.name]
        if (
            element.get("type") not in ("revolute", "continuous")
            or element.find("mimic") is not None
        ):
            raise ValueError("This version supports independent revolute joints")
        low, high = relative_limits[index]
        limit = element.find("limit")
        if element.get("type") == "revolute":
            if (
                limit is None
                or low < float(limit.get("lower")) - 1e-6
                or high > float(limit.get("upper")) + 1e-6
            ):
                raise ValueError(f"Operating limits outside the URDF limits: {joint.name}")
        element.set("type", "revolute")
        if limit is None:
            limit = ET.SubElement(element, "limit")
        limit.attrib.update(
            lower=str(low),
            upper=str(high),
            effort=str(joint.stall_torque),
            velocity=str(joint.no_load_speed),
        )
    gravity = [finite_number(value) for value in profile.get("gravity", [0, 0, -9.80665])]
    timestep = finite_number(profile.get("physics_timestep", 0.001))
    if len(gravity) != 3 or not 0 < timestep <= 0.01:
        raise ValueError("Invalid gravity or integration timestep")
    fingerprint = hashlib.sha256((xml + json.dumps(profile, sort_keys=True)).encode()).hexdigest()[
        :16
    ]
    model = RobotModel(
        str(profile.get("name", root.get("name"))),
        fingerprint,
        ET.tostring(root, encoding="unicode"),
        joints,
        gravity,
        timestep,
        profile.get("actuators_calibrated") is True,
        xml,
        profile,
        packages,
        source.parent,
        coordinate_matrix=matrix,
    )
    model.visual_tree = visual_manifest(model)
    model.fingerprint = hashlib.sha256(
        (model.fingerprint + json.dumps(model.mesh_hashes, sort_keys=True)).encode()
    ).hexdigest()[:16]
    return model
