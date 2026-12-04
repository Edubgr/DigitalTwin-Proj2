"""Thread-safe virtual controller/plant with a deterministic simulation clock."""

import threading
import time

import numpy as np
from config import DEFAULT_PID_GAINS, PWM_MIN
from motor_controller import MotorController
from pid import PID
from pid_config import GAIN_NAMES, finite_number
from serial_manager import MovingAverage

from .actuators import Actuators
from .engine import DynamicsEngine
from .model_loader import load_model
from .trajectory import SimulationTrajectory


class SimulationService:
    def __init__(self, profile_path):
        self.profile_path = profile_path
        self.lock = threading.RLock()
        self.description = None
        self.engine = None
        self.running = False
        self.gravity_enabled = True
        self.compensation_enabled = False
        self.error = None
        self.targets = []
        self.pwm = []
        self.pid_pwm = []
        self.gravity_pwm = []
        self.torque = []
        self._gain_values = None
        self.reference_mode = "external"
        self.trajectory = None
        self.trajectory_generation = 0
        self.trajectory_start = 0.0
        self.trajectory_phase = "idle"
        self.trajectory_error = None
        self.settled_cycles = 0
        self.controller_mode = "ideal"
        self._sensor_filters = []
        self._wall_started = None
        self._sim_started = 0
        self._last_time_factor = None

    def initialize(self):
        with self.lock:
            self.running = False
            self._wall_started = None
            self._last_time_factor = None
            try:
                self.description = load_model(self.profile_path)
                self.engine = DynamicsEngine(self.description)
                self.engine.set_gravity(self.gravity_enabled)
                self.actuators = Actuators(self.description.joints)
                self.controller = MotorController(
                    [
                        PID(
                            **DEFAULT_PID_GAINS,
                            time_fn=lambda: self.engine.data.time,
                            quantize_output=False,
                            derivative_on_measurement=True,
                            derivative_filter_tau=0.03,
                            conditional_integration=True,
                        )
                        for _ in self.description.joints
                    ],
                    continuous=True,
                    pwm_min=0,
                )
                self.targets = [joint.initial_degrees for joint in self.description.joints]
                self.running = False
                self.error = None
                self._gain_values = None
                self.use_external_targets()
                self._clear_outputs()
                self._sensor_filters = [MovingAverage(3) for _ in self.description.joints]
            except Exception as exc:
                self.engine = None
                self.error = str(exc)
                raise

    def _clear_outputs(self):
        count = len(self.targets)
        self.pwm = [0.0] * count
        self.pid_pwm = [0.0] * count
        self.gravity_pwm = [0.0] * count
        self.torque = [0.0] * count

    def require_ready(self):
        if self.engine is None:
            raise ValueError(self.error or "Simulator not initialized")
        if self.error:
            raise ValueError(f"Reset the simulation: {self.error}")

    def configure(self, data):
        mode = data.get("controller_mode", self.controller_mode)
        if mode not in ("ideal", "hardware_replica"):
            raise ValueError("Invalid controller mode")
        values = {}
        for field in ("gravity_enabled", "compensation_enabled"):
            if field in data:
                if type(data[field]) is not bool:
                    raise ValueError(f"{field} must be a boolean")
                values[field] = data[field]
        if mode == "hardware_replica" and values.get("compensation_enabled"):
            raise ValueError(
                "Compensation is not implemented in the physical controller; use ideal mode"
            )
        with self.lock:
            self.require_ready()
            for field, value in values.items():
                setattr(self, field, value)
            self.engine.set_gravity(self.gravity_enabled)
            if mode == "hardware_replica":
                self.compensation_enabled = False
            if mode != self.controller_mode:
                self.controller_mode = mode
                self.controller.continuous = mode == "ideal"
                self.controller.pwm_min = PWM_MIN if mode == "hardware_replica" else 0
                for pid in self.controller.pid:
                    pid.quantize_output = mode == "hardware_replica"
                    pid.derivative_on_measurement = mode == "ideal"
                    pid.derivative_filter_tau = 0.03 if mode == "ideal" else 0
                    pid.conditional_integration = mode == "ideal"
                self.controller.reset(enabled=self.running)
                for sensor in self._sensor_filters:
                    sensor.reset()

    def start(self):
        with self.lock:
            self.require_ready()
            self.controller.reset(enabled=True)
            self.running = True
            self._wall_started = time.perf_counter()
            self._sim_started = float(self.engine.data.time)

    def time_factor(self):
        if not self.running or self._wall_started is None:
            return self._last_time_factor
        elapsed = time.perf_counter() - self._wall_started
        return (
            (float(self.engine.data.time) - self._sim_started) / elapsed
            if elapsed > 0.001
            else None
        )

    def use_external_targets(self):
        with self.lock:
            self.reference_mode = "external"
            self.trajectory = None
            self.trajectory_phase = "idle"
            self.trajectory_error = None

    def start_reference(self, data, *, streaming=False):
        with self.lock:
            self.require_ready()
            trajectory = SimulationTrajectory.from_request(data, self.description)
            reset_start = data.get("reset_start", False)
            if type(reset_start) is not bool:
                raise ValueError("reset_start must be a boolean")
            if reset_start or not self.running:
                self.reset(trajectory.sample(0))
            self.targets = trajectory.sample(0)
            if not self.running:
                self.start()
            self.reference_mode = "viewer_stream" if streaming else "trajectory"
            self.trajectory = None if streaming else trajectory
            self.trajectory_generation += 1
            self.trajectory_start = float(self.engine.data.time)
            self.trajectory_phase = "streaming" if streaming else "playing"
            self.trajectory_error = None
            self.settled_cycles = 0
            return self.trajectory_generation

    def stream_reference(self, data):
        with self.lock:
            self.require_ready()
            if not self.running or self.reference_mode != "viewer_stream":
                raise ValueError("Simulation streaming is not active")
            reference = SimulationTrajectory.from_request(
                {
                    "joint_names": data.get("joint_names"),
                    "points": [{"t": 0, "q": data.get("q")}],
                },
                self.description,
            )
            self.targets = reference.sample(0)

    def set_reference(self, degrees):
        with self.lock:
            self.targets = list(degrees)

    def reset_reference(self, data):
        with self.lock:
            self.require_ready()
            reference = SimulationTrajectory.from_request(data, self.description)
            self.reset(reference.sample(0))
            self.targets = reference.sample(0)
            self.trajectory_generation += 1

    def _advance_reference(self, *, settling=True):
        if self.trajectory is None:
            return
        elapsed = float(self.engine.data.time) - self.trajectory_start
        self.targets = self.trajectory.sample(elapsed)
        if elapsed < self.trajectory.duration:
            return
        if self.trajectory_phase in ("complete", "failed"):
            return
        self.trajectory_phase = "settling"
        if not settling:
            return
        error = np.max(np.abs(np.array(self.targets) - self.engine.positions_degrees()))
        speed = np.max(np.abs(self.engine.velocity))
        self.settled_cycles = (
            self.settled_cycles + 1 if error <= 1 and speed <= np.deg2rad(3) else 0
        )
        if self.settled_cycles >= 10:
            self.trajectory_phase = "complete"
        elif elapsed > self.trajectory.duration + 8:
            # Keep pursuing the target; a timeout is not a completion or a cancellation.
            self.trajectory_error = None

    def pause(self, *, preserve_reference=False):
        with self.lock:
            self._last_time_factor = self.time_factor()
            self.running = False
            if self.reference_mode != "external" and not preserve_reference:
                self.trajectory_phase = "stopped"
            self._clear_outputs()
            if self.engine is not None:
                self.engine.data.qvel[:] = 0

    def reset(self, positions=None):
        with self.lock:
            if self.engine is None:
                raise ValueError(self.error or "Simulator not initialized")
            joints = self.description.joints
            values = [joint.initial_degrees for joint in joints] if positions is None else positions
            if not isinstance(values, list) or len(values) != len(joints):
                raise ValueError("Position count does not match the model")
            values = [finite_number(value) for value in values]
            if any(
                not joint.min_degrees <= value <= joint.max_degrees
                for joint, value in zip(joints, values, strict=True)
            ):
                raise ValueError("Reset position is outside operating limits")
            self.pause()
            self.engine.reset(values)
            self.controller.reset()
            for sensor in self._sensor_filters:
                sensor.reset()
            self.error = None
            self.use_external_targets()

    def step(self, targets, gains, interval, *, enabled=None):
        with self.lock:
            if not self.running:
                return
            try:
                if "_domains" in gains:
                    gains = gains["_domains"][
                        "physical" if self.controller_mode == "hardware_replica" else "simulation"
                    ]
                if self.reference_mode != "external":
                    self._advance_reference(settling=False)
                    targets = self.targets.copy()
                if len(targets) != len(self.description.joints):
                    raise ValueError("Target count does not match the model")
                targets = [finite_number(value) for value in targets]
                values = [
                    tuple(finite_number(gains[f"motor_{i}"][key]) for key in GAIN_NAMES)
                    for i in range(len(targets))
                ]
                self.targets = targets
                if values != self._gain_values:
                    for controller, gain in zip(self.controller.pid, values, strict=True):
                        controller.kp, controller.ki, controller.kd = gain
                        controller.reset()
                    self._gain_values = values
                positions = self.engine.positions_degrees()
                if self.controller_mode == "hardware_replica":
                    measured = []
                    for joint, value, sensor in zip(
                        self.description.joints, positions, self._sensor_filters, strict=True
                    ):
                        ratio = (value - joint.min_degrees) / (
                            joint.max_degrees - joint.min_degrees
                        )
                        adc = round(
                            joint.adc_at_min + ratio * (joint.adc_at_max - joint.adc_at_min)
                        )
                        measured.append(
                            joint.adc_to_degrees(int(sensor.update(max(0, min(4095, adc)))))
                        )
                    positions = measured
                gravity = self.engine.gravity_torque()
                feedforward = (
                    self.actuators.gravity_pwm(gravity)
                    if self.compensation_enabled
                    else np.zeros(len(targets))
                )
                feedforward = np.clip(feedforward, -255, 255)
                active = [True] * len(targets) if enabled is None else enabled
                if len(active) != len(targets) or any(type(value) is not bool for value in active):
                    raise ValueError("Invalid joint enable mask")
                for index, value in enumerate(active):
                    if not value:
                        feedforward[index] = 0
                        self.controller.pid[index].reset()
                        self.controller.stopped[index] = True
                        self.controller.settling[index] = 0
                for pid, bias in zip(self.controller.pid, feedforward, strict=True):
                    pid.output_min, pid.output_max = -255 - bias, 255 - bias
                self.pid_pwm = [
                    self.controller.command(i, target, position) if active[i] else 0
                    for i, (target, position) in enumerate(zip(targets, positions, strict=True))
                ]
                self.gravity_pwm = feedforward.tolist()
                self.pwm = np.clip(np.array(self.pid_pwm) + feedforward, -255, 255).tolist()
                steps = round(interval / self.description.timestep)
                if steps < 1 or abs(steps * self.description.timestep - interval) > 1e-9:
                    raise ValueError("The physics timestep must divide the control cycle exactly")
                for _ in range(steps):
                    torque = self.actuators.torque(self.pwm, self.engine.velocity)
                    self.engine.step(torque)
                    if self.description.profile.get("stop_on_contact") and self.engine.data.ncon:
                        raise RuntimeError("Contact detected in the model; execution paused")
                self.torque = torque.tolist()
                self._advance_reference()
            except Exception as exc:
                self.pause()
                if not np.all(np.isfinite(self.engine.position)):
                    self.engine.reset([joint.initial_degrees for joint in self.description.joints])
                self.error = str(exc)

    def snapshot(self):
        with self.lock:
            positions = self.engine.positions_degrees() if self.engine is not None else []
            return {
                "available": self.engine is not None,
                "running": self.running,
                "status": "error" if self.error else "running" if self.running else "paused",
                "error_message": self.error,
                "gravity_enabled": self.gravity_enabled,
                "compensation_enabled": self.compensation_enabled,
                "compensation_active": self.compensation_enabled and self.gravity_enabled,
                "time": float(self.engine.data.time) if self.engine is not None else 0,
                "target": self.targets.copy(),
                "joint_position": self.engine.position.tolist() if self.engine is not None else [],
                "joint_velocity": self.engine.velocity.tolist() if self.engine is not None else [],
                "joint_target": [
                    joint.to_radians(value)
                    for joint, value in zip(self.description.joints, self.targets, strict=True)
                ]
                if self.engine is not None
                else [],
                "reference_mode": self.reference_mode,
                "real_time_factor": self.time_factor(),
                "controller_mode": self.controller_mode,
                "contact_count": int(self.engine.data.ncon) if self.engine is not None else 0,
                "contacts_enabled": bool(
                    self.description and self.description.profile.get("contacts_enabled", False)
                ),
                "trajectory": {
                    "generation": self.trajectory_generation,
                    "phase": self.trajectory_phase,
                    "elapsed": max(0, float(self.engine.data.time) - self.trajectory_start)
                    if self.engine is not None
                    else 0,
                    "duration": self.trajectory.duration if self.trajectory else 0,
                    "error": self.trajectory_error,
                    "warning": "The simulation has not settled at the target within 8 s; execution remains active"
                    if self.trajectory_phase == "settling"
                    and self.trajectory is not None
                    and self.engine is not None
                    and float(self.engine.data.time) - self.trajectory_start
                    > self.trajectory.duration + 8
                    else None,
                },
                "position": positions,
                "error": [
                    target - position
                    for target, position in zip(self.targets, positions, strict=True)
                ]
                if positions
                else [],
                "pwm": self.pwm.copy(),
                "pid_pwm": self.pid_pwm.copy(),
                "gravity_pwm": self.gravity_pwm.copy(),
                "torque": self.torque.copy(),
                "model": self.description.metadata() if self.description is not None else None,
            }
