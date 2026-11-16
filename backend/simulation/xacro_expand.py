"""Expand Xacro in an isolated process with an explicit ROS package map."""

import json
import sys

import xacro
import xacro.substitution_args


def main():
    packages = json.loads(sys.argv[2])

    def find_package(name):
        if name not in packages:
            raise ValueError(f"Xacro package not configured: {name}")
        return packages[name]

    # Xacro's ROS lookup is isolated here; no global patch in the web process.
    xacro.substitution_args._eval_find = find_package
    xacro.substitution_args._eval_dict["find"] = find_package
    arguments = json.loads(sys.argv[3])
    document = xacro.process_file(sys.argv[1], mappings=arguments)
    sys.stdout.buffer.write(document.toxml().encode("utf-8"))


if __name__ == "__main__":
    main()
