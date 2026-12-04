"""Real/virtual execution coordinator and timestamped experiment recording."""

import asyncio
import hashlib
import importlib.metadata
import time
from collections import deque
from pathlib import Path

from config import CONTROL_INTERVAL, DEFAULT_PHYSICAL_PID_GAINS, DEFAULT_PID_GAINS, MOTOR_COUNT
from execution import PhysicalExecution
from motor_controller import MotorController
from pid import PID
from pid_config import finite_number, pid_snapshot
from test_profiles import PROFILE_DURATIONS, evaluate_profile
from timing import LoopTiming


def adc_to_degree(adc):
    """Provisional ADC mapping: 4095 -> 0°, 0 -> 180°."""
    return 180.0 - max(0, min(4095, adc)) / 4095.0 * 180.0


class RobotControl:
    def __init__(self, esp32):
        self.esp32 = esp32
        self.sequential_io = getattr(esp32, "sequential_io", False) is True
        self.architecture = (
            "sequential"
            if self.sequential_io
            else (
                "concurrent"
                if getattr(esp32, "architecture", None) == "concurrent"
                else "current_asyncio_backend"
            )
        )
        self.pid = [PID(**DEFAULT_PID_GAINS) for _ in range(MOTOR_COUNT)]
        self.physical_pid = [PID(**DEFAULT_PHYSICAL_PID_GAINS) for _ in range(MOTOR_COUNT)]
        self.targets = [0.0] * MOTOR_COUNT
        self.joint_enabled = [True] * MOTOR_COUNT
        self._joint_control_revision = 0
        self.limits = [(0.0, 180.0)] * MOTOR_COUNT
        self._build_controller()
        self.control_enabled = False
        self.arming = False
        self.activation_epoch = 0
        self.simulation = None
        self.execution_mode = "simulation"
        self.test_running = False
        self.test_data = []
        self.test_start_time = None
        self.test_profile_active = False
        self.test_profile_motor = 0
        self.test_profile_name = None
        self.test_profile_start = None
        self.timestamp = time.perf_counter()
        self.overruns = 0
        self.timing = LoopTiming(CONTROL_INTERVAL, architecture=self.architecture)
        self.physical = PhysicalExecution()
        self.warnings = {}
        self.owner_id = None
        self.store = None
        self.experiment_id = None
        self.recording_active = False
        self.recent_simulation = deque(maxlen=100)
        self._last_real_sample = None
        self.proximity_paused = False
        self.proximity_resuming = False
        self._proximity_started_at = None
        self._proximity_sim_running = False
        self._proximity_boot_id = None

    def _build_controller(self):
        self.controller = MotorController(self.physical_pid)
        self.motor_stopped = self.controller.stopped
        self.motor_settling = self.controller.settling

    def attach_simulation(self, simulation):
        self.simulation = simulation
        if simulation.description is None:
            return
        joints = simulation.description.joints
        if len(joints) != len(self.pid):
            self.pid[:] = [PID(**DEFAULT_PID_GAINS) for _ in joints]
            self.physical_pid[:] = [PID(**DEFAULT_PHYSICAL_PID_GAINS) for _ in joints]
            self.targets[:] = [joint.initial_degrees for joint in joints]
            self.joint_enabled[:] = [True] * len(joints)
            self._build_controller()
        self.limits = [(joint.min_degrees, joint.max_degrees) for joint in joints]
        self.targets[:] = [
            max(low, min(high, target))
            for target, (low, high) in zip(self.targets, self.limits, strict=True)
        ]

    def reset_pid(self):
        for controller in self.physical_pid:
            controller.reset()

    def warn(self, component, message, *, code="runtime_error", location=None):
        key = f"{component}:{code}"
        previous = self.warnings.get(key)
        if previous and previous["message"] == str(message):
            return
        warning = {
            "component": component,
            "code": code,
            "message": str(message),
            "severity": "warning",
            "timestamp": time.perf_counter(),
        }
        if location:
            warning["location"] = location
        self.warnings[key] = warning
        self.record_event("warning", **warning)

    @property
    def hardware_available(self):
        if self.simulation is not None and self.simulation.engine is None:
            return False
        ready = (
            len(self.pid) == MOTOR_COUNT and bool(self.esp32.connected) and bool(self.esp32.ready)
        )
        if ready:
            positions = self._positions(self.esp32.get_feedback())
            return all(
                low - 1 <= value <= high + 1
                for value, (low, high) in zip(positions, self.limits, strict=True)
            )
        return False

    def enable(self):
        """Legacy viewer command: enable the physical controller only."""
        if self.control_enabled:
            return
        sensor = self.esp32.get_feedback().get("proximity")
        if (
            isinstance(sensor, dict)
            and sensor.get("available")
            and (not sensor.get("valid") or sensor.get("state") != "clear")
        ):
            raise ValueError("Presence sensor inhibits motion: check sensor status and clearance")
        if len(self.pid) != MOTOR_COUNT:
            raise ValueError("The current hardware has exactly 3 motors")
        if not self.hardware_available:
            raise ValueError("RUN requires recent FB2 telemetry")
        feedback = self.esp32.get_feedback()
        if (
            not isinstance(feedback.get("position"), list)
            or len(feedback["position"]) != MOTOR_COUNT
        ):
            raise ValueError("Invalid physical measurement")
        positions = self._positions(feedback)
        self.esp32.arm_control()
        self.activation_epoch += 1
        self.targets[:] = positions
        self.physical.arm(positions)
        self.warnings.pop("Robot connection:communication_lost", None)
        self.warnings.pop("Proximity:proximity_stop", None)
        if self.simulation is not None:
            self.simulation.pause()
            self.simulation.use_external_targets()
        self.controller.reset(enabled=True)
        self.control_enabled = True
        self.arming = True
        self.arm_started_at = time.perf_counter()
        self.arm_hold_current = True
        self.execution_mode = "real"
        self.esp32.request_command(
            0, 0, 0, allowed=lambda: self.control_enabled and self.hardware_available
        )

    def start_execution(self, mode, *, hold_current=False):
        if type(hold_current) is not bool:
            raise ValueError("hold_current must be a boolean")
        sensor = self.esp32.get_feedback().get("proximity")
        if (
            mode != "simulation"
            and isinstance(sensor, dict)
            and sensor.get("available")
            and (not sensor.get("valid") or sensor.get("state") != "clear")
        ):
            raise ValueError("Presence sensor inhibits motion: check sensor status and clearance")
        if mode not in ("simulation", "both", "real"):
            raise ValueError("Invalid execution mode")
        if mode != "real":
            if self.simulation is None:
                raise ValueError("Simulator unavailable")
            self.simulation.require_ready()
        if mode != "simulation" and not self.hardware_available:
            raise ValueError("Robot unavailable: check ESP32 USB connection and recent telemetry")
        self.stop_motors()
        desired = self.targets.copy()
        if hold_current:
            desired = (
                self._positions(self.esp32.get_feedback())
                if mode != "simulation"
                else self.simulation.engine.positions_degrees()
            )
            self.targets[:] = desired
        if mode != "simulation":
            self.enable()
            self.targets[:] = desired
            self.arm_hold_current = hold_current
        if mode != "real":
            self.simulation.use_external_targets()
            self.simulation.start()
        self.execution_mode = mode

    def finish_arming(self, *, hold_current=True):
        if not self.arming:
            return
        if not self.control_enabled or not self.hardware_available:
            raise ValueError("Arming interrupted by unavailable telemetry")
        positions = self._positions(self.esp32.get_feedback())
        if self.proximity_resuming:
            now = time.perf_counter()
            self.physical.resume(now, positions)
            if self.test_profile_start is not None:
                self.test_profile_start += now - self._proximity_started_at
            self.controller.reset(enabled=True)
            self.proximity_paused = self.proximity_resuming = False
            self._proximity_started_at = None
            self.arming = False
            if self._proximity_sim_running and self.simulation is not None:
                self.simulation.start()
            self.warnings.pop("Proximity:proximity_pause", None)
            self.record_event("proximity_resume")
            return
        self.physical.arm(positions)
        if hold_current:
            self.targets[:] = positions
        self.controller.reset(enabled=True)
        if self.execution_mode == "both" and self.simulation is not None:
            self.simulation.reset(positions)
            self.simulation.start()
        self.arming = False

    def stop_motors(self, reason="Execution interrupted", *, communication_error=False):
        self.proximity_paused = self.proximity_resuming = False
        self._proximity_started_at = None
        self._proximity_sim_running = False
        self.warnings.pop("Proximity:proximity_pause", None)
        self.activation_epoch += 1
        self.control_enabled = False
        self.arming = False
        self.esp32.request_stop()
        self.controller.reset()
        self.physical.cancel(reason)
        if communication_error:
            self.warn("Robot connection", reason, code="communication_lost")
        self.test_profile_active = False
        self.test_running = False
        if self.simulation is not None:
            self.simulation.pause()
        self.record_event(
            "stop",
            reason=reason,
            telemetry=self.esp32.get_feedback(),
            stage="requested",
        )
        self.recording_active = False

    def update_proximity_interlock(self, telemetry, now):
        """Pause an active IR run; only firmware-confirmed 2 s clearance permits resume."""
        if not self.control_enabled:
            return
        sensor = telemetry.get("proximity")
        if self.proximity_paused and (
            not telemetry.get("valid")
            or not isinstance(sensor, dict)
            or not sensor.get("available")
            or not sensor.get("valid")
            or telemetry.get("boot_id") != self._proximity_boot_id
        ):
            self.stop_motors("Telemetry lost during presence pause", communication_error=True)
            return
        if not isinstance(sensor, dict) or not sensor.get("available"):
            return
        blocked = sensor.get("state") != "clear"
        interrupted = blocked or sensor.get("latched") and not self.arming
        if not sensor.get("valid") or (interrupted and sensor.get("kind") != "infrared"):
            self.stop_motors("Presence interlock: execution stopped")
            self.warn(
                "Proximity", "Check sensor status before restarting RUN", code="proximity_stop"
            )
            return
        if sensor.get("kind") != "infrared":
            return
        if interrupted and not self.proximity_paused:
            self.proximity_paused = True
            self._proximity_started_at = now
            self._proximity_boot_id = telemetry.get("boot_id")
            self.physical.pause(now)
            self._proximity_sim_running = bool(self.simulation and self.simulation.running)
            if self._proximity_sim_running:
                self.simulation.pause(preserve_reference=True)
            self.controller.reset()
            self._joint_control_revision += 1
            self.esp32.request_stop()
            self.arming = False
            self.warn(
                "Proximity",
                "Motion paused; automatic resume after 2 seconds clear",
                code="proximity_pause",
            )
            self.record_event("proximity_pause")
        if not self.proximity_paused:
            return
        if blocked:
            if self.proximity_resuming:
                self.esp32.request_stop()
            self.proximity_resuming = self.arming = False
            return
        # Six-field IR telemetry proves the deployed firmware enforces the delay.
        if sensor.get("clear_remaining_ms") != 0:
            self.stop_motors("Infrared firmware requires the 2-second clearance protocol")
            return
        if not self.proximity_resuming:
            if not self.hardware_available:
                self.stop_motors(
                    "Invalid telemetry during presence resume", communication_error=True
                )
                return
            try:
                self.esp32.arm_control()
            except (ConnectionError, OSError) as exc:
                self.stop_motors(str(exc), communication_error=True)
                return
            self.proximity_resuming = self.arming = True
            self.arm_started_at = now
            self.arm_hold_current = False

    def start_physical_trajectory(self, data):
        if self.proximity_paused:
            raise ValueError("Execution paused by presence sensor")
        if self.arming:
            raise ValueError("Wait for the ESP32 arming acknowledgement")
        if not self.control_enabled or not self.hardware_available or self.simulation is None:
            raise ValueError("Enable RUN with valid telemetry before executing")
        model = self.simulation.description
        if data.get("model_id") != model.fingerprint:
            raise ValueError("The plan model changed; reload and replan")
        if type(data.get("simulate", False)) is not bool:
            raise ValueError("simulate must be a boolean")
        if data.get("simulate", False):
            self.simulation.require_ready()
        initial_measurement = self._positions(self.esp32.get_feedback())
        path = self.physical.start(data, model, time.perf_counter(), initial_measurement)
        if data.get("simulate", False):
            self.simulation.reset(initial_measurement)
            self.simulation.start()
            self.simulation.start_reference({**data, "reset_start": False}, streaming=True)
        self.targets[:] = path.positions[-1]
        self.execution_mode = "both" if self.simulation.running else "real"
        self.record_event(
            "physical_trajectory",
            trajectory=data,
            run_id=self.physical.run_id,
            initial_measurement=initial_measurement,
        )

    def set_target(self, motor, target, *, profile=False, scope="all"):
        if not 0 <= motor < len(self.targets):
            raise ValueError("Invalid motor")
        locked = self.test_profile_active and motor == self.test_profile_motor
        if (profile and not locked) or (locked and not profile):
            return
        low, high = self.limits[motor]
        self.targets[motor] = max(low, min(high, finite_number(target)))
        if self.physical.path is not None:
            self.physical.cancel("Manual reference replaced the trajectory")
        if self.simulation is not None and scope != "real":
            self.simulation.use_external_targets()

    def start_profile(self, motor, name):
        if not 0 <= motor < len(self.targets) or name not in PROFILE_DURATIONS:
            raise ValueError("Invalid motor or profile")
        self.test_profile_motor = motor
        self.test_profile_name = name
        self.test_profile_start = time.perf_counter()
        self.test_profile_active = True
        self._update_profile(self.test_profile_start)

    def _update_profile(self, now):
        if self.proximity_paused:
            return
        if not self.test_profile_active or self.test_profile_name is None:
            return
        elapsed = max(0, now - self.test_profile_start)
        duration = PROFILE_DURATIONS[self.test_profile_name]
        self.set_target(
            self.test_profile_motor,
            evaluate_profile(self.test_profile_name, min(elapsed, duration)),
            profile=True,
        )
        if elapsed >= duration:
            self.test_profile_active = False
            self.stop_recording("Profile completed")

    def execution_state(self):
        return {
            "architecture": self.architecture,
            "mode": self.execution_mode,
            "joint_enabled": self.joint_enabled.copy(),
            "real_running": self.control_enabled,
            "proximity_paused": self.proximity_paused,
            "proximity_resuming": self.proximity_resuming,
            "running": self.control_enabled
            or (self.simulation is not None and self.simulation.running),
            "test_running": self.test_running,
            "profile_active": self.test_profile_active,
            "overruns": self.overruns,
            "owner_id": self.owner_id,
            "warnings": [dict(warning) for warning in self.warnings.values()]
            + [dict(warning) for warning in self.physical.warnings],
            "arming": self.arming,
            "activation_epoch": self.activation_epoch,
            "trajectory": self.physical.snapshot(
                self.simulation.description if self.simulation else None
            ),
            "experiment_id": self.experiment_id,
        }

    def _positions(self, feedback):
        if self.simulation is not None and self.simulation.description is not None:
            values = [
                joint.adc_to_degrees(adc)
                for joint, adc in zip(
                    self.simulation.description.joints, feedback["position"], strict=False
                )
            ]
        else:
            values = [adc_to_degree(adc) for adc in feedback["position"]]
        return (values + [0.0] * len(self.targets))[: len(self.targets)]

    def feedback(self):
        feedback = self.esp32.get_feedback()
        positions = self._positions(feedback)
        return {
            "type": "feedback",
            "timestamp": self.timestamp,
            "robot": bool(feedback.get("valid", False)) and len(self.pid) == MOTOR_COUNT,
            "hardware_ready": self.hardware_available,
            "telemetry": {
                key: value
                for key, value in feedback.items()
                if key not in ("position", "command", "servo")
            },
            "position": positions,
            "target": self.targets.copy(),
            "error": [
                target - position for target, position in zip(self.targets, positions, strict=True)
            ],
            "pwm": (
                feedback.get("applied_command", [None] * MOTOR_COUNT) + [None] * len(self.targets)
            )[: len(self.targets)],
            "requested_pwm": feedback["command"],
            "joint_position": [
                joint.to_radians(value)
                for joint, value in zip(self.simulation.description.joints, positions, strict=True)
            ]
            if self.simulation and self.simulation.description
            else [],
            "gripper_closed": feedback["servo"],
            "pid": pid_snapshot(self.pid),
            "physical_pid": pid_snapshot(self.physical_pid),
            "joint_enabled": self.joint_enabled.copy(),
            "execution": self.execution_state(),
            "simulation": self.simulation.snapshot() if self.simulation is not None else None,
        }

    def motor_command(self, index, position):
        if not self.joint_enabled[index]:
            return 0
        target = (
            self.physical.reference[index]
            if self.control_enabled and len(self.physical.reference) == len(self.targets)
            else self.targets[index]
        )
        return self.controller.command(index, target, position)

    def queue_real_command(self, commands):
        values = [
            value if enabled and not self.arming else 0
            for value, enabled in zip(commands, self.joint_enabled, strict=True)
        ]
        revision = self._joint_control_revision
        self.esp32.request_command(
            *values,
            allowed=lambda: (
                self.control_enabled
                and self.hardware_available
                and (not self.proximity_paused or self.proximity_resuming)
                and revision == self._joint_control_revision
            ),
        )

    def set_joint_enabled(self, index, enabled):
        if type(index) is not int or not 0 <= index < len(self.joint_enabled):
            raise ValueError("Invalid motor")
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if self.joint_enabled[index] == enabled:
            return
        self.joint_enabled[index] = enabled
        self._joint_control_revision += 1
        self.physical_pid[index].reset()
        self.pid[index].reset()
        self.controller.stopped[index] = True
        self.controller.settling[index] = 0
        if self.control_enabled:
            telemetry = self.esp32.get_feedback()
            if len(self.physical.reference) == len(self.targets):
                self.physical.reference[index] = self._positions(telemetry)[index]
                self.physical.velocity[index] = 0
            current = list(telemetry.get("command") or [0] * len(self.targets))
            current[index] = 0
            self.queue_real_command(current)
        self.record_event("joint_control", motor=index, enabled=enabled)

    def record_event(self, kind, **details):
        if self.store is not None and self.experiment_id and self.recording_active:
            try:
                self.store.event(
                    self.experiment_id, {"type": kind, "timestamp": time.perf_counter(), **details}
                )
            except OSError as exc:
                self.recording_active = False
                self.test_running = False
                self.warn("Recording", f"Recording stopped: {exc}; motion remains active")

    def start_recording(self):
        if self.recording_active:
            self.stop_recording("New recording started")
        self.test_data = []
        self.test_start_time = time.perf_counter()
        self.test_running = False
        if self.store is not None:
            model = self.simulation.description if self.simulation else None
            source = b"".join(
                (Path(__file__).parent / name).read_bytes()
                for name in (
                    "control.py",
                    "pid.py",
                    "motor_controller.py",
                    "serial_manager.py",
                    "execution.py",
                    "simulation/engine.py",
                    "simulation/service.py",
                    "simulation/actuators.py",
                    "scene_config.py",
                    "model_manifest.py",
                    "simulation/model_loader.py",
                    "websocket_api.py",
                )
            )
            manifest = {
                "protocol": 2,
                "software_hash": hashlib.sha256(source).hexdigest(),
                "pid": pid_snapshot(self.pid),
                "physical_pid": pid_snapshot(self.physical_pid),
                "model": model.metadata() if model else None,
                "urdf": model.original_urdf if model else None,
                "visual_tree": model.visual_tree if model else None,
                "asset_catalog": model.asset_catalog if model else {},
                "profile": model.profile if model else None,
                "firmware": self.esp32.get_feedback().get("firmware"),
                "firmware_source_hash": hashlib.sha256(
                    Path(__file__).resolve().parents[1].joinpath("espcontrol.ino").read_bytes()
                ).hexdigest(),
                "dependencies": {
                    name: importlib.metadata.version(name)
                    for name in ("mujoco", "numpy", "pyserial", "xacro", "fastapi")
                },
                "mode": self.execution_mode,
                "host_architecture": self.architecture,
                "test_profile": {
                    "name": self.test_profile_name,
                    "motor": self.test_profile_motor,
                    "started_at": self.test_profile_start,
                },
                "simulation_settings": {
                    key: self.simulation.snapshot()[key]
                    for key in ("gravity_enabled", "compensation_enabled", "controller_mode")
                }
                if self.simulation
                else None,
            }
            self.experiment_id = self.store.start(manifest, model.asset_bytes if model else None)
        self.test_running = True
        self.recording_active = True

    def stop_recording(self, reason="Recording ended"):
        if self.test_running:
            self.record_event("recording_stopped", reason=reason)
        self.test_running = False
        self.recording_active = False

    def record_sample(self, positions, commands, *, control_telemetry=None):
        if not self.test_running:
            return
        if self.test_start_time is None:
            self.test_start_time = self.timestamp
        simulated = self.simulation.snapshot() if self.simulation is not None else None
        if simulated is not None:
            model = simulated.pop("model")
            simulated["model_id"] = model["fingerprint"] if model else None
        telemetry = self.esp32.get_feedback()
        control_input = positions.copy()
        positions = self._positions(telemetry)
        sample = {
            "time": self.timestamp - self.test_start_time,
            "timestamp": self.timestamp,
            "position": positions.copy(),
            "target": self.targets.copy(),
            "error": [
                target - position for target, position in zip(self.targets, positions, strict=True)
            ],
            "pwm": telemetry.get("applied_command", [None] * len(commands)),
            "requested_pwm": commands.copy(),
            "control_input_position": control_input,
            "control_input_at": (control_telemetry or telemetry).get(
                "measurement_at", (control_telemetry or telemetry).get("received_at")
            ),
            "physical_reference": self.physical.reference.copy(),
            "joint_enabled": self.joint_enabled.copy(),
            "real_connected": bool(telemetry.get("valid", False)) and len(self.pid) == MOTOR_COUNT,
            "telemetry": telemetry,
            "pid": pid_snapshot(self.pid),
            "physical_pid": pid_snapshot(self.physical_pid),
            "mode": self.execution_mode,
            "simulation": simulated,
        }
        # Match a cached simulation state to the acquisition/receive time, not a new wall stamp.
        received = telemetry.get(
            "measurement_at", telemetry.get("acquired_at", telemetry.get("received_at"))
        )
        if received is not None and self.recent_simulation:
            distance, match = min(
                ((abs(stamp - received), value) for stamp, value in self.recent_simulation),
                key=lambda item: item[0],
            )
            sample["comparison_age"] = distance
            if (
                distance <= CONTROL_INTERVAL * 2
                and telemetry.get("valid")
                and telemetry.get("protocol") == 2
                and len(self.pid) == MOTOR_COUNT
            ):
                sample["residual"] = [
                    real - predicted
                    for real, predicted in zip(positions, match["position"], strict=True)
                ]
        self.test_data.append(sample)
        if self.store is not None and self.experiment_id:
            try:
                self.store.sample(self.experiment_id, sample)
            except OSError as exc:
                self.recording_active = self.test_running = False
                self.warn("Recording", f"Recording stopped: {exc}; motion remains active")

    async def run(self):
        deadline = time.perf_counter()
        while True:
            cycle_release = deadline
            cycle_started = time.perf_counter()
            if self.sequential_io:
                self.esp32.poll_input()
            self._update_profile(time.perf_counter())
            telemetry = self.esp32.get_feedback()
            self.update_proximity_interlock(telemetry, time.perf_counter())
            positions = self._positions(telemetry)
            if self.control_enabled and self.arming:
                if self.esp32.armed_confirmed:
                    self.finish_arming(hold_current=self.arm_hold_current)
                elif time.perf_counter() - self.arm_started_at > 0.3:
                    self.stop_motors("ESP32 did not acknowledge arming", communication_error=True)
            if (
                self.control_enabled
                and not self.proximity_paused
                and (not self.hardware_available or not self.esp32.commands_healthy)
            ):
                self.stop_motors(
                    "Invalid telemetry, serial transmission or acknowledgement",
                    communication_error=True,
                )
            if (
                self.control_enabled
                and not self.arming
                and not self.proximity_paused
                and self.simulation
                and self.simulation.description
            ):
                self.physical.update(
                    time.perf_counter(),
                    CONTROL_INTERVAL,
                    self.targets,
                    positions,
                    telemetry,
                    self.simulation.description,
                )
            commands = [
                self.motor_command(i, position)
                if self.control_enabled and not self.arming and not self.proximity_paused
                else 0
                for i, position in enumerate(positions)
            ]
            if self.control_enabled and (not self.proximity_paused or self.proximity_resuming):
                self.queue_real_command(commands)
            if self.sequential_io:
                self.esp32.flush_output()
            if self.simulation is not None and self.simulation.running:
                if self.control_enabled and self.simulation.reference_mode == "viewer_stream":
                    self.simulation.set_reference(self.physical.reference)
                await asyncio.to_thread(
                    self.simulation.step,
                    self.physical.reference.copy() if self.control_enabled else self.targets.copy(),
                    {
                        "_domains": {
                            "physical": pid_snapshot(self.physical_pid),
                            "simulation": pid_snapshot(self.pid),
                        }
                    },
                    CONTROL_INTERVAL,
                    enabled=self.joint_enabled.copy(),
                )
                if self.simulation.error:
                    self.warn("Simulation", self.simulation.error)
                elif self.simulation.reference_mode != "external" and not self.control_enabled:
                    self.targets[:] = self.simulation.snapshot()["target"]
                self.recent_simulation.append((time.perf_counter(), self.simulation.snapshot()))
            self.timestamp = time.perf_counter()
            self.record_sample(positions, commands, control_telemetry=telemetry)
            deadline += CONTROL_INTERVAL
            now = time.perf_counter()
            schedule_reset = now - deadline > 5 * CONTROL_INTERVAL
            self.timing.record(
                cycle_release,
                cycle_started,
                now,
                telemetry,
                real_running=self.control_enabled,
                proximity_paused=self.proximity_paused,
                simulation_running=bool(self.simulation and self.simulation.running),
                schedule_reset=schedule_reset,
            )
            if schedule_reset:
                self.overruns += 1
                if self.control_enabled:
                    self.warn(
                        "Control loop",
                        "Control cycle deadline exceeded 50 ms",
                        code="cycle_overrun",
                    )
                deadline = now  # No unbounded catch-up or variable physics steps.
            await asyncio.sleep(max(0, deadline - now))
