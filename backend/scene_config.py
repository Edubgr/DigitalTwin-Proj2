"""Validated environment/payload shared by physics, visualization and MoveIt."""

import copy
import hashlib
import json
import xml.etree.ElementTree as ET

from pid_config import finite_number


def vector(value, label):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{label} must contain 3 values")
    return [finite_number(item) for item in value]


def normalize_scene(profile):
    environment = []
    items = profile.get("environment", [])
    if not isinstance(items, list):
        raise ValueError("environment must be a list")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError("An obstacle must be an object")
        size = vector(item.get("size"), "size")
        if min(size) <= 0:
            raise ValueError("Environment dimensions must be positive")
        environment.append(
            {
                "name": str(item.get("name", f"obstacle_{index}")),
                "size": size,
                "position": vector(item.get("position", [0, 0, 0]), "position"),
                "rpy": vector(item.get("rpy", [0, 0, 0]), "rpy"),
            }
        )
    if len({item["name"] for item in environment}) != len(environment):
        raise ValueError("Duplicate obstacle names")
    payload = copy.deepcopy(profile.get("payload"))
    if payload is not None:
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        mass = finite_number(payload.get("mass"))
        size = vector(payload.get("size"), "payload.size")
        if mass <= 0 or min(size) <= 0:
            raise ValueError("Payload mass and dimensions must be positive")
        payload = {
            "mass": mass,
            "size": size,
            "position": vector(payload.get("position", [0, 0, 0]), "payload.position"),
            "rpy": vector(payload.get("rpy", [0, 0, 0]), "payload.rpy"),
            "com": vector(payload.get("com", [0, 0, 0]), "payload.com"),
            "link": str(payload.get("link", profile["tip_link"])),
        }
    for key in ("contacts_enabled", "stop_on_contact"):
        if type(profile.get(key, False)) is not bool:
            raise ValueError(f"{key} must be a boolean")
    if profile.get("stop_on_contact") and not profile.get("contacts_enabled"):
        raise ValueError("stop_on_contact requires contacts_enabled")
    return {"environment": environment, "payload": payload}


def scene_hash(scene):
    return hashlib.sha256(json.dumps(scene, sort_keys=True).encode()).hexdigest()


def with_payload(xml, scene):
    payload = scene.get("payload")
    if payload is None:
        return xml
    root = ET.fromstring(xml)
    if root.find(f"link[@name='{payload['link']}']") is None:
        raise ValueError("Payload link not found")
    if root.find("link[@name='twin_payload']") is not None:
        raise ValueError("The name twin_payload is reserved for the configured payload")
    link = ET.SubElement(root, "link", name="twin_payload")
    inertial = ET.SubElement(link, "inertial")
    ET.SubElement(inertial, "origin", xyz=" ".join(map(str, payload["com"])))
    ET.SubElement(inertial, "mass", value=str(payload["mass"]))
    x, y, z = payload["size"]
    mass = payload["mass"]
    ET.SubElement(
        inertial,
        "inertia",
        ixx=str(mass * (y * y + z * z) / 12),
        iyy=str(mass * (x * x + z * z) / 12),
        izz=str(mass * (x * x + y * y) / 12),
        ixy="0",
        ixz="0",
        iyz="0",
    )
    for tag in ("visual", "collision"):
        ET.SubElement(
            ET.SubElement(ET.SubElement(link, tag), "geometry"),
            "box",
            size=" ".join(map(str, payload["size"])),
        )
    joint = ET.SubElement(root, "joint", name="twin_payload_fixed", type="fixed")
    ET.SubElement(
        joint,
        "origin",
        xyz=" ".join(map(str, payload["position"])),
        rpy=" ".join(map(str, payload["rpy"])),
    )
    ET.SubElement(joint, "parent", link=payload["link"])
    ET.SubElement(joint, "child", link="twin_payload")
    return ET.tostring(root, encoding="unicode")
