"""Physical reference generation and measured arrival tracking."""

import math
import uuid

from config import PWM_MIN
from simulation.trajectory import SimulationTrajectory


class PhysicalExecution:
    def __init__(self):
        self.run_id = None
        self.phase = "idle"
        self.error = None
        self.path = None
        self.started_at = 0
        self.reference = []
        self.velocity = []
        self.settled = 0
        self.previous_measurement = None
        self.previous_measurement_at = None
        self.measured_speed = None
        self.last_sequence = None
        self.stall_since = []
        self.stall_position = []
        self.warnings = []
        self.paused_at = None
        self.phase_before_pause = None

    def arm(self, positions):
        self.paused_at = None
        self.path = None
        self.phase = "holding"
        self.error = None
        self.reference = list(positions)
        self.velocity = [0.0] * len(positions)
        self.previous_measurement = None
        self.previous_measurement_at = None
        self.stall_since = [None] * len(positions)
        self.stall_position = list(positions)
        self.measured_speed = None
        self.warnings = []

    def start(self, data, model, now, positions):
        path = SimulationTrajectory.from_request(data, model)
        for left, right, a, b in zip(
            path.times, path.times[1:], path.positions, path.positions[1:], strict=False
        ):
            for joint, start, end in zip(model.joints, a, b, strict=True):
                if abs(math.radians(end - start)) / (right - left) > joint.max_velocity * 1.05:
                    raise ValueError(f"Trajectory exceeds the velocity limit of {joint.name}")
        # Tracking lag between Path steps must not reject the next command.
        # Start at the measurement; update() bounds reference speed/acceleration
        # while following the planned targets, without claiming physical arrival.
        self.arm(positions)
        self.path = path
        self.run_id = str(uuid.uuid4())
        self.phase = "playing"
        self.started_at = now
        self.settled = 0
        return path

    def cancel(self, reason="Execution interrupted"):
        self.paused_at = None
        self.path = None
        self.velocity = [0.0] * len(self.reference)
        self.phase = "cancelled"
        self.error = reason

    def pause(self, now):
        if self.paused_at is not None:
            return
        self.paused_at = now
        self.phase_before_pause = self.phase
        self.phase = "paused"
        self.velocity = [0.0] * len(self.reference)

    def resume(self, now, positions):
        if self.paused_at is None:
            return
        self.started_at += now - self.paused_at
        self.paused_at = None
        self.phase = self.phase_before_pause
        self.reference = list(positions)
        self.velocity = [0.0] * len(positions)
        self.previous_measurement = None
        self.previous_measurement_at = None
        self.measured_speed = None
        self.settled = 0
        self.stall_since = [None] * len(positions)
        self.stall_position = list(positions)

    def update(self, now, interval, desired, positions, telemetry, model):
        if self.paused_at is not None:
            return self.reference
        self.warnings = []
        elapsed = now - self.started_at
        target = self.path.sample(elapsed) if self.path is not None else list(desired)
        # Bound reference acceleration and speed even for manually entered steps.
        for i, joint in enumerate(model.joints):
            distance = target[i] - self.reference[i]
            max_speed = math.degrees(joint.max_velocity)
            acceleration = math.degrees(joint.max_acceleration)
            braking_speed = math.sqrt(2 * acceleration * abs(distance))
            requested = math.copysign(min(max_speed, braking_speed), distance) if distance else 0
            delta = max(
                -acceleration * interval, min(acceleration * interval, requested - self.velocity[i])
            )
            self.velocity[i] += delta
            step = self.velocity[i] * interval
            if abs(step) >= abs(distance) and step * distance >= 0:
                self.reference[i], self.velocity[i] = target[i], 0
            else:
                self.reference[i] += step
        sample_at = telemetry.get("measurement_at", telemetry.get("received_at"))
        sequence = telemetry.get("sequence")
        new_sample = sample_at is not None and sample_at != self.previous_measurement_at
        if new_sample:
            if self.previous_measurement is not None:
                dt = sample_at - self.previous_measurement_at
                self.measured_speed = (
                    [
                        (b - a) / dt
                        for a, b in zip(self.previous_measurement, positions, strict=True)
                    ]
                    if dt > 0
                    else None
                )
            self.previous_measurement = list(positions)
            self.previous_measurement_at = sample_at
            self.last_sequence = sequence
        applied = telemetry.get("applied_command") or [None] * len(positions)
        for i, value in enumerate(positions):
            demanding = (
                applied[i] is not None
                and abs(applied[i]) >= PWM_MIN
                and abs(self.reference[i] - value) > 3
            )
            if not demanding or abs(value - self.stall_position[i]) >= 0.2:
                self.stall_since[i] = None
                self.stall_position[i] = value
            elif self.stall_since[i] is None:
                self.stall_since[i] = now
            elif now - self.stall_since[i] > 2:
                self.warnings.append(
                    {
                        "component": f"Motor {model.joints[i].name}",
                        "code": "motor_not_moving",
                        "message": "No movement detected while commanded; execution remains active",
                        "severity": "warning",
                    }
                )
        if self.path is None:
            return self.reference
        if elapsed >= self.path.duration:
            self.phase = "settling"
            arrived = (
                max(abs(a - b) for a, b in zip(self.path.positions[-1], positions, strict=True))
                <= 2.5
            )
            stopped = (
                self.measured_speed is not None and max(abs(v) for v in self.measured_speed) <= 3
            )
            if new_sample:
                self.settled = self.settled + 1 if arrived and stopped else 0
            if self.settled >= 10:
                self.phase = "complete"
                self.path = None
            elif elapsed > self.path.duration + 8:
                self.warnings.append(
                    {
                        "component": "Physical trajectory",
                        "code": "arrival_timeout",
                        "message": "Arrival not confirmed within the expected time; still waiting for the target",
                        "severity": "warning",
                    }
                )
        return self.reference

    def snapshot(self, model=None):
        return {
            "run_id": self.run_id,
            "phase": self.phase,
            "error": self.error,
            "warnings": [dict(warning) for warning in self.warnings],
            "reference": self.reference.copy(),
            "velocity": self.velocity.copy(),
            "joint_reference": [
                joint.to_radians(value)
                for joint, value in zip(model.joints, self.reference, strict=True)
            ]
            if model and len(model.joints) == len(self.reference)
            else [],
            "measured_speed": self.measured_speed,
        }
