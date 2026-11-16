"""Independent-drive radian references, sampled as motor degrees in simulation time."""

from bisect import bisect_right
from dataclasses import dataclass

from pid_config import finite_number


@dataclass(frozen=True)
class SimulationTrajectory:
    times: tuple
    positions: tuple

    @classmethod
    def from_request(cls, data, model):
        names = data.get("joint_names")
        expected = [joint.name for joint in model.joints]
        if (
            not isinstance(names, list)
            or len(names) != len(expected)
            or set(names) != set(expected)
        ):
            raise ValueError("The trajectory must name every model joint without duplicates")
        points = data.get("points")
        if not isinstance(points, list) or not points or len(points) > 20000:
            raise ValueError("Trajectory is empty or contains more than 20000 points")
        indices = [names.index(name) for name in expected]
        times, positions = [], []
        for point in points:
            if not isinstance(point, dict):
                raise ValueError("Invalid trajectory point")
            timestamp = finite_number(point.get("t"))
            if timestamp < 0 or (times and timestamp <= times[-1]):
                raise ValueError("Times must be nonnegative and strictly increasing")
            q = point.get("q")
            if not isinstance(q, list) or len(q) != len(expected):
                raise ValueError("Joint count does not match the trajectory")
            radians = [finite_number(q[index]) for index in indices]
            degrees = []
            for joint, value in zip(model.joints, radians, strict=True):
                angle = joint.to_degrees(value)
                if not joint.min_degrees - 1e-4 <= angle <= joint.max_degrees + 1e-4:
                    raise ValueError(f"{joint.name}: trajectory outside simulation profile limits")
                degrees.append(max(joint.min_degrees, min(joint.max_degrees, angle)))
            times.append(timestamp)
            positions.append(tuple(degrees))
        return cls(tuple(times), tuple(positions))

    @property
    def duration(self):
        return self.times[-1]

    def sample(self, elapsed):
        if elapsed <= self.times[0]:
            return list(self.positions[0])
        if elapsed >= self.duration:
            return list(self.positions[-1])
        index = bisect_right(self.times, elapsed) - 1
        ratio = (elapsed - self.times[index]) / (self.times[index + 1] - self.times[index])
        return [
            a + (b - a) * ratio
            for a, b in zip(self.positions[index], self.positions[index + 1], strict=True)
        ]
