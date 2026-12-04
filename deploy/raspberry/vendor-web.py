"""Download pinned browser assets and verify npm integrity before extraction."""

import base64
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path


def vendor(name, version, destination, select):
    with urllib.request.urlopen(
        f"https://registry.npmjs.org/{name}/{version}", timeout=30
    ) as response:
        metadata = json.load(response)
    with urllib.request.urlopen(metadata["dist"]["tarball"], timeout=60) as response:
        data = response.read(30_000_001)
    if len(data) > 30_000_000:
        raise ValueError("Package size limit exceeded")
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    if integrity != metadata["dist"]["integrity"]:
        raise ValueError("Package integrity mismatch")
    count = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            target = select(member.name)
            if target is None or not member.isfile():
                continue
            output = destination / target
            if not output.resolve().is_relative_to(destination.resolve()):
                raise ValueError("Unsafe archive path")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(archive.extractfile(member).read())
            count += 1
    return {"package": name, "version": version, "integrity": integrity, "files": count}


def main():
    root = Path(__file__).resolve().parents[2] / "frontend/static/vendor"
    results = [
        vendor(
            "three",
            "0.160.0",
            root / "three",
            lambda name: (
                "three.module.js"
                if name == "package/build/three.module.js"
                else "LICENSE"
                if name == "package/LICENSE"
                else name.removeprefix("package/")
                if name
                in (
                    "package/examples/jsm/loaders/STLLoader.js",
                    "package/examples/jsm/controls/OrbitControls.js",
                )
                else None
            ),
        ),
        vendor(
            "chart.js",
            "4.4.1",
            root / "chartjs",
            lambda name: (
                "chart.umd.js"
                if name == "package/dist/chart.umd.js"
                else "LICENSE.md"
                if name == "package/LICENSE.md"
                else None
            ),
        ),
    ]
    (root / "manifest.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
