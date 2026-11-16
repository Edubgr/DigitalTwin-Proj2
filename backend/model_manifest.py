"""One URDF identity and visual tree for the API, viewer and ROS handshake."""

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from scene_config import scene_hash, with_payload


def numbers(element, key, default):
    return (
        [float(value) for value in element.get(key, default).split()]
        if element is not None
        else [float(value) for value in default.split()]
    )


def describe_urdf(xml):
    root = ET.fromstring(xml)
    joints = []
    links = []
    for link in root.findall("link"):
        inertia = link.find("inertial")
        links.append(
            {
                "name": link.get("name"),
                "inertial": ET.tostring(inertia, encoding="unicode")
                if inertia is not None
                else None,
            }
        )
    for joint in root.findall("joint"):
        origin = joint.find("origin")
        joints.append(
            {
                "name": joint.get("name"),
                "type": joint.get("type"),
                "parent": joint.find("parent").get("link"),
                "child": joint.find("child").get("link"),
                "xyz": numbers(origin, "xyz", "0 0 0"),
                "rpy": numbers(origin, "rpy", "0 0 0"),
                "axis": numbers(joint.find("axis"), "xyz", "1 0 0"),
            }
        )
    return root, links, joints


def kinematic_identity(xml):
    root, _, joints = describe_urdf(xml)
    inertias = []
    for link in root.findall("link"):
        inertial = link.find("inertial")
        if inertial is None:
            inertias.append({"name": link.get("name"), "mass": None})
            continue
        inertias.append(
            {
                "name": link.get("name"),
                "mass": float(inertial.find("mass").get("value")),
                "xyz": numbers(inertial.find("origin"), "xyz", "0 0 0"),
                "rpy": numbers(inertial.find("origin"), "rpy", "0 0 0"),
                "inertia": {
                    key: float(value) for key, value in inertial.find("inertia").attrib.items()
                },
            }
        )
    return hashlib.sha256(
        json.dumps(
            {
                "joints": sorted(joints, key=lambda item: item["name"]),
                "links": sorted(inertias, key=lambda item: item["name"]),
                "coordinates": root.find("twin_coordinates").attrib
                if root.find("twin_coordinates") is not None
                else None,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def visual_manifest(model):
    root, _, joints = describe_urdf(
        with_payload(model.original_urdf, model.profile.get("scene", {"payload": None}))
    )
    assets = {}
    asset_bytes = {}
    catalog = {}
    digests = {}
    links = []
    for link in root.findall("link"):
        visuals = []
        for visual_index, visual in enumerate(link.findall("visual")):
            origin = visual.find("origin")
            geometry = visual.find("geometry")
            if geometry is None:
                continue
            item = {"xyz": numbers(origin, "xyz", "0 0 0"), "rpy": numbers(origin, "rpy", "0 0 0")}
            mesh = geometry.find("mesh")
            if mesh is not None:
                filename = mesh.get("filename", "")
                if filename.startswith("package://"):
                    package, relative = filename[10:].split("/", 1)
                    path = Path(model.packages[package]) / relative
                else:
                    path = Path(filename.removeprefix("file://"))
                    if not path.is_absolute():
                        path = model.source_directory / path
                path = path.resolve()
                identifier = hashlib.sha256(str(path).encode()).hexdigest()[:20]
                assets[identifier] = path
                asset_bytes[identifier] = path.read_bytes()
                catalog[filename] = identifier
                digests[f"{link.get('name')}:{visual_index}"] = hashlib.sha256(
                    asset_bytes[identifier]
                ).hexdigest()
                item.update(
                    kind="mesh",
                    url=f"/assets/model/{identifier}",
                    scale=numbers(mesh, "scale", "1 1 1"),
                )
            elif geometry.find("box") is not None:
                item.update(kind="box", size=numbers(geometry.find("box"), "size", "1 1 1"))
            elif geometry.find("sphere") is not None:
                item.update(kind="sphere", radius=float(geometry.find("sphere").get("radius")))
            elif geometry.find("cylinder") is not None:
                element = geometry.find("cylinder")
                item.update(
                    kind="cylinder",
                    radius=float(element.get("radius")),
                    length=float(element.get("length")),
                )
            else:
                continue
            visuals.append(item)
        links.append({"name": link.get("name"), "visuals": visuals})
        for index, mesh in enumerate(link.findall("collision/geometry/mesh")):
            filename = mesh.get("filename", "")
            if filename.startswith("package://"):
                package, relative = filename[10:].split("/", 1)
                path = Path(model.packages[package]) / relative
            else:
                path = Path(filename.removeprefix("file://"))
                if not path.is_absolute():
                    path = model.source_directory / path
            path = path.resolve()
            identifier = hashlib.sha256(str(path).encode()).hexdigest()[:20]
            assets[identifier] = path
            if identifier not in asset_bytes:
                asset_bytes[identifier] = path.read_bytes()
            catalog[filename] = identifier
            digests[f"{link.get('name')}:collision:{index}"] = hashlib.sha256(
                asset_bytes[identifier]
            ).hexdigest()
    model.assets = assets
    model.asset_bytes = asset_bytes
    model.asset_catalog = catalog
    model.mesh_hashes = digests
    names = [joint.name for joint in model.joints]
    active = {joint["name"]: joint for joint in joints}
    planar = len(names) == 3 and all(
        abs(value) < 1e-8 for joint in joints for value in joint["rpy"]
    )
    planar = (
        planar
        and active[names[0]]["axis"][2] == 1
        and all(abs(active[name]["axis"][1]) == 1 for name in names[1:])
    )
    link_names = {link["name"] for link in links}
    leaves = link_names - {joint["parent"] for joint in joints}
    tip = model.profile.get("tip_link", "tool0" if "tool0" in link_names else sorted(leaves)[-1])
    return {
        "links": links,
        "joints": joints,
        "joint_names": names,
        "coordinate_matrix": model.coordinate_matrix.tolist(),
        "base_link": model.profile["base_link"],
        "tip_link": tip,
        "workspace_supported": planar,
        "kinematic_hash": kinematic_identity(model.original_urdf),
        "environment": model.profile.get("scene", {}).get("environment", []),
        "scene_hash": scene_hash(model.profile.get("scene", {"environment": [], "payload": None})),
    }
