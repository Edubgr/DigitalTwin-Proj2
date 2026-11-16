"""Offline plant replay using recorded PWM and archived model/assets, never serial I/O."""

import base64
import copy
import hashlib
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import yaml
from simulation.actuators import Actuators
from simulation.engine import DynamicsEngine
from simulation.model_loader import load_model


def replay_session(session):
    manifest = session["manifest"]
    rows = [
        row["simulation"]
        for row in session["samples"]
        if (row.get("simulation") or {}).get("available")
    ]
    if not rows:
        raise ValueError("The session contains no simulation samples")
    with tempfile.TemporaryDirectory(prefix="twin-replay-") as directory:
        parent = Path(directory)
        assets = {}
        for identifier, digest in manifest.get("artifacts", {}).items():
            data = base64.b64decode(session["artifacts_base64"][digest])
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Model artifact hash mismatch")
            assets[identifier] = data
        root = ET.fromstring(manifest["urdf"])
        catalog = manifest.get("asset_catalog", {})
        for mesh in root.findall(".//mesh"):
            filename = mesh.get("filename")
            identifier = catalog.get(filename)
            if identifier is None or identifier not in assets:
                raise ValueError(f"Mesh missing from the session archive: {filename}")
            suffix = Path(filename).suffix or ".stl"
            path = parent / (identifier + suffix)
            path.write_bytes(assets[identifier])
            mesh.set("filename", str(path))
        (parent / "recorded.urdf").write_text(
            ET.tostring(root, encoding="unicode"), encoding="utf-8"
        )
        profile = copy.deepcopy(manifest["profile"])
        profile["urdf"] = "recorded.urdf"
        path = parent / "profile.yaml"
        path.write_text(yaml.safe_dump(profile), encoding="utf-8")
        model = load_model(path)
        engine = DynamicsEngine(model)
        actuators = Actuators(model.joints)

        def restore(row):
            engine.reset(row["position"])
            engine.data.qvel[engine.v_indices] = model.to_urdf(
                row.get("joint_velocity", [0] * len(model.joints))
            )
            engine.data.time = row["time"]

        restore(rows[0])
        errors = []
        resets = 0
        for row in rows[1:]:
            delta = row["time"] - engine.data.time
            if delta < -1e-8 or not row["running"]:
                restore(row)
                resets += 1
                continue
            steps = round(delta / model.timestep)
            if abs(steps * model.timestep - delta) > 1e-6:
                raise ValueError("Samples do not match the archived physics timestep")
            engine.set_gravity(row["gravity_enabled"])
            for _ in range(steps):
                engine.step(actuators.torque(row["pwm"], engine.velocity))
            errors.append(np.array(engine.positions_degrees()) - row["position"])
        matrix = np.array(errors)
        return {
            "samples_replayed": len(errors),
            "resets_or_pauses": resets,
            "rmse_degrees": np.sqrt(np.mean(matrix**2, axis=0)).tolist() if errors else [],
            "maximum_error_degrees": float(np.max(np.abs(matrix))) if errors else 0,
            "model_id": manifest.get("model", {}).get("fingerprint"),
        }
