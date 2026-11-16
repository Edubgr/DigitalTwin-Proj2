"""Independent drive angles versus serial URDF joint coordinates."""

import math

import numpy as np


class JointCoordinates:
    def __init__(self, root, names, urdf_limits):
        self.names = list(names)
        self.matrix = np.eye(len(names))
        self.limits = dict(urdf_limits)
        self.reference_link = self.orientation_link = None
        node = root.find("twin_coordinates")
        if node is not None:
            if node.get("joints", "").split() != names:
                raise ValueError("Coordinate mapping joint order mismatch")
            self.matrix = np.array(
                [float(value) for value in node.get("matrix", "").split()]
            ).reshape((len(names), len(names)))
            limits = np.array([float(value) for value in node.get("limits", "").split()]).reshape(
                (len(names), 2)
            )
            if (
                not np.all(np.isfinite(self.matrix))
                or not np.all(np.isfinite(limits))
                or np.any(limits[:, 0] >= limits[:, 1])
            ):
                raise ValueError("Invalid independent drive coordinates")
            self.limits = dict(zip(names, limits.tolist(), strict=True))
            self.reference_link = node.get("reference_link")
            self.orientation_link = node.get("orientation_link")
        self.inverse = np.linalg.inv(self.matrix)
        self.coupled = not np.allclose(self.matrix, np.eye(len(names)))
        if self.coupled and (
            len(names) != 3 or not np.allclose(self.matrix, [[1, 0, 0], [0, 1, 0], [0, 1, 1]])
        ):
            raise ValueError("Unsupported planning coordinate mapping")

    def to_urdf(self, angles):
        return (self.matrix @ np.asarray(angles)).tolist()

    def from_urdf(self, angles):
        return (self.inverse @ np.asarray(angles)).tolist()

    def relative_limits(self, limits):
        values = np.asarray(limits)
        positive, negative = np.maximum(self.matrix, 0), np.minimum(self.matrix, 0)
        return np.column_stack(
            (
                positive @ values[:, 0] + negative @ values[:, 1],
                positive @ values[:, 1] + negative @ values[:, 0],
            )
        ).tolist()

    @staticmethod
    def retime(points, velocity_scale, acceleration_scale):
        """Enforce drive-space rates after converting a MoveIt relative-joint path."""
        factor = 1.0
        previous_velocity = None
        previous_dt = None
        for left, right in zip(points, points[1:], strict=False):
            dt = right["t"] - left["t"]
            if dt <= 0:
                raise ValueError("MoveIt returned non-increasing trajectory times")
            velocity = (np.array(right["q"]) - left["q"]) / dt
            factor = max(factor, float(np.max(np.abs(velocity))) / velocity_scale)
            if previous_velocity is not None:
                acceleration = (velocity - previous_velocity) / ((dt + previous_dt) / 2)
                factor = max(
                    factor,
                    math.sqrt(float(np.max(np.abs(acceleration))) / (2 * acceleration_scale)),
                )
            previous_velocity, previous_dt = velocity, dt
        for point in points:
            point["t"] *= factor
        return points
