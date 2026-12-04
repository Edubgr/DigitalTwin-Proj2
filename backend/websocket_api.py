"""WebSocket protocol and client lifecycle for the robot dashboard."""

import asyncio
import json
import logging
import time
import uuid
from types import SimpleNamespace

from config import EXECUTION_LEASE_TIMEOUT, FEEDBACK_INTERVAL
from fastapi import WebSocket, WebSocketDisconnect
from pid_config import GAIN_NAMES, finite_number, pid_snapshot, save_pid_config

logger = logging.getLogger(__name__)


class RobotWebSocket:
    def __init__(self, control, config_path):
        self.control = control
        self.config_path = config_path
        self.clients = set()
        self.sessions = {}
        self.owner = None
        self.owner_seen = None
        self.pid_lock = asyncio.Lock()

    def session_id(self, websocket):
        if websocket not in self.sessions:
            self.sessions[websocket] = str(uuid.uuid4())
        return self.sessions[websocket]

    def release_owner(self):
        self.owner = None
        self.owner_seen = None
        self.control.owner_id = None

    def expire_owner(self):
        if (
            self.owner is not None
            and self.owner_seen is not None
            and time.monotonic() - self.owner_seen > EXECUTION_LEASE_TIMEOUT
        ):
            if self.control.execution_state()["running"]:
                self.control.stop_motors("Operator heartbeat lost", communication_error=True)
            self.release_owner()

    def authorize(self, websocket, data):
        self.expire_owner()
        kind = data.get("type")
        if kind in ("get_pid", "get_simulation", "get_test_data", "heartbeat"):
            if kind == "heartbeat" and self.owner is websocket:
                self.owner_seen = time.monotonic()
            return
        if kind == "stop":
            return  # An explicit STOP is always available; passive disconnect is not STOP.
        if self.owner is not None and self.owner is not websocket:
            raise ValueError("Another session controls execution; this connection is an observer")
        starting = kind in (
            "enable_pid",
            "start_execution",
            "start_real_trajectory",
            "start_simulation_trajectory",
            "start_simulation_stream",
            "start_experiment",
        )
        if starting or self.control.execution_state()["running"]:
            self.owner = websocket
            self.owner_seen = time.monotonic()
            self.control.owner_id = self.session_id(websocket)

    @staticmethod
    async def send(websocket, payload):
        await websocket.send_text(json.dumps(payload, allow_nan=False))

    async def handle_gripper(self, websocket, data, *, context=None):
        # Capture at receipt, so a queued command cannot leak into a later RUN.
        activation, operator = context or (self.control.activation_epoch, self.owner)

        def allowed():
            return (
                self.control.control_enabled
                and not self.control.proximity_paused
                and not self.control.arming
                and self.control.activation_epoch == activation
                and self.owner is operator
            )

        result = {
            "type": "gripper_ack",
            "request_id": data.get("request_id"),
            "ok": False,
            "motion_complete": False,
        }
        submitted = False
        try:
            if type(data.get("closed")) is not bool:
                raise ValueError("closed must be a boolean")
            if data.get("mode") != "run" or not self.control.control_enabled:
                raise RuntimeError("The physical gripper requires active RUN")
            if self.control.proximity_paused:
                result["deferred"] = True
                await self.send(websocket, result)
                return
            if not allowed():
                raise RuntimeError("RUN interrupted")
            await asyncio.to_thread(self.control.esp32.wait_armed)
            if self.control.proximity_paused:
                result["deferred"] = True
                await self.send(websocket, result)
                return
            submitted = True
            closed = await asyncio.to_thread(
                self.control.esp32.set_servo,
                data["closed"],
                allowed=allowed,
            )
            if not allowed():
                raise RuntimeError("RUN interrupted")
            result.update(ok=True, closed=closed)
        except Exception as exc:
            if not submitted and self.control.control_enabled and self.control.proximity_paused:
                result["deferred"] = True
            else:
                result["error"] = str(exc)
        await self.send(websocket, result)

    async def set_pid(self, websocket, data):
        async with self.pid_lock:
            self.authorize(websocket, data)
            await self._set_pid_locked(websocket, data)

    async def _set_pid_locked(self, websocket, data):
        domain = data.get("domain", "simulation")
        if domain not in ("simulation", "physical"):
            raise ValueError("Invalid PID domain")
        controllers = self.control.pid if domain == "simulation" else self.control.physical_pid
        motor = data.get("motor", "all")
        if motor != "all" and str(motor) not in map(str, range(len(self.control.pid))):
            raise ValueError("Invalid motor")
        indices = range(len(self.control.pid)) if motor == "all" else [int(motor)]
        default = controllers[0 if motor == "all" else int(motor)]
        gains = {name: finite_number(data.get(name, getattr(default, name))) for name in GAIN_NAMES}
        if any(not 0 <= value <= 1000 for value in gains.values()):
            raise ValueError("Gains must be between 0 and 1000")
        # Persist first: a failed write must not acknowledge unsaved gains.
        previous = pid_snapshot(controllers)
        proposal = [
            SimpleNamespace(**previous[f"motor_{index}"]) for index in range(len(controllers))
        ]
        for index in indices:
            for name, value in gains.items():
                setattr(proposal[index], name, value)
        path = (
            self.config_path
            if domain == "simulation"
            else self.config_path.with_name("physical_pid_config.json")
        )
        operator = self.owner
        await asyncio.to_thread(save_pid_config, path, proposal)
        if operator is not None and self.owner is not operator:
            await asyncio.to_thread(
                save_pid_config, path, [SimpleNamespace(**values) for values in previous.values()]
            )
            raise ValueError("Session ownership expired while saving PID gains")
        for index in indices:
            for name, value in gains.items():
                setattr(controllers[index], name, value)
            controllers[index].reset()
        self.control.record_event("pid", domain=domain, gains=pid_snapshot(controllers))
        await self.send(
            websocket,
            {
                "type": "pid_ack",
                "domain": domain,
                "motor": motor,
                **gains,
                "all": pid_snapshot(controllers),
            },
        )

    async def dispatch(self, websocket, data):
        self.authorize(websocket, data)
        try:
            await self._dispatch(websocket, data)
        except Exception:
            if not self.control.execution_state()["running"] and self.owner is websocket:
                self.release_owner()
            raise
        if data.get("type") == "stop" or (
            self.owner is websocket and not self.control.execution_state()["running"]
        ):
            self.release_owner()

    async def _dispatch(self, websocket, data):
        control = self.control
        kind = data.get("type")
        if data.get("scope", "all") not in ("all", "real"):
            raise ValueError("Invalid command scope")
        if kind == "heartbeat":
            return
        if kind == "set_joint_enabled":
            control.set_joint_enabled(data.get("motor"), data.get("enabled"))
            await self.send(
                websocket,
                {"type": "joint_control_ack", "joint_enabled": control.joint_enabled.copy()},
            )
        elif kind in ("set_target", "apply_test_target"):
            control.set_target(
                int(data.get("motor", 0)),
                data.get("target", 0),
                profile=kind == "apply_test_target",
                scope=data.get("scope", "all"),
            )
        elif kind == "set_targets":
            values = data.get("targets")
            if not isinstance(values, list) or len(values) != len(control.targets):
                raise ValueError(f"targets requires {len(control.targets)} values")
            values = [finite_number(value) for value in values]
            for index, value in enumerate(values):
                control.set_target(index, value, scope=data.get("scope", "all"))
        elif kind == "start_test_profile":
            motor = int(data.get("motor", 0))
            control.start_profile(motor, data.get("profile", "step_90"))
        elif kind == "stop_test_profile":
            control.test_profile_active = False
        elif kind == "set_pid":
            await self.set_pid(websocket, data)
        elif kind == "get_pid":
            domain = data.get("domain", "simulation")
            await self.send(
                websocket,
                {
                    "type": "pid_state",
                    "domain": domain,
                    "all": pid_snapshot(
                        control.physical_pid if domain == "physical" else control.pid
                    ),
                },
            )
        elif kind == "enable_pid":
            control.enable()
            try:
                await asyncio.to_thread(control.esp32.wait_armed)
                control.finish_arming()
            except (OSError, ValueError) as exc:
                control.stop_motors(str(exc), communication_error=True)
                raise ValueError(str(exc)) from exc
            await self.send(
                websocket, {"type": "execution_ack", "execution": control.execution_state()}
            )
        elif kind == "start_real_trajectory":
            if control.control_enabled and control.proximity_paused:
                # A browser Path may finish planning just as presence pauses RUN.
                # Do not turn this temporary pause into a failed sequence step.
                await self.send(
                    websocket,
                    {
                        "type": "physical_deferred",
                        "request_id": data.get("request_id"),
                        "execution": control.execution_state(),
                    },
                )
                return
            control.start_physical_trajectory(data)
            await self.send(
                websocket,
                {
                    "type": "physical_ack",
                    "request_id": data.get("request_id"),
                    "execution": control.execution_state(),
                },
            )
        elif kind == "start_execution":
            hold_current = data.get("hold_current", False)
            control.start_execution(data.get("mode", "simulation"), hold_current=hold_current)
            if control.control_enabled:
                try:
                    await asyncio.to_thread(control.esp32.wait_armed)
                    control.finish_arming(hold_current=hold_current)
                except (OSError, ValueError) as exc:
                    control.stop_motors(str(exc), communication_error=True)
                    raise ValueError(str(exc)) from exc
            await self.send(
                websocket,
                {
                    "type": "execution_ack",
                    "execution": control.execution_state(),
                    "targets": control.targets.copy(),
                },
            )
        elif kind in (
            "start_simulation_trajectory",
            "start_simulation_stream",
            "simulation_reference",
            "stop_simulation",
            "reset_simulation_pose",
        ):
            if control.simulation is None:
                raise ValueError("Simulator unavailable")
            if kind == "stop_simulation":
                await asyncio.to_thread(control.simulation.pause)
                control.record_event("simulation_paused")
            elif kind == "reset_simulation_pose":
                await asyncio.to_thread(control.simulation.reset_reference, data)
                control.record_event("simulation_reset", reference=data)
            elif kind == "simulation_reference":
                await asyncio.to_thread(control.simulation.stream_reference, data)
                return
            else:
                if control.test_running or control.test_profile_active:
                    raise ValueError("Finish the dashboard test before executing a trajectory")
                await asyncio.to_thread(
                    control.simulation.start_reference,
                    data,
                    streaming=kind == "start_simulation_stream",
                )
                control.record_event("simulation_reference_started", reference=data)
            control.execution_mode = (
                "both"
                if control.control_enabled and control.simulation.running
                else "real"
                if control.control_enabled
                else "simulation"
            )
            await self.send(
                websocket,
                {
                    "type": "simulation_ack",
                    "request_id": data.get("request_id"),
                    "simulation": control.simulation.snapshot(),
                },
            )
        elif kind == "configure_simulation":
            if control.simulation is None:
                raise ValueError("Simulator unavailable")
            await asyncio.to_thread(control.simulation.configure, data)
            control.record_event("simulation_config", configuration=data)
            await self.send(
                websocket,
                {
                    "type": "simulation_state",
                    "request_id": data.get("request_id"),
                    "simulation": control.simulation.snapshot(),
                },
            )
        elif kind == "reset_simulation":
            if control.simulation is None:
                raise ValueError("Simulator unavailable")
            source = data.get("source", "initial")
            if source not in ("initial", "target", "real"):
                raise ValueError("Invalid reset source")
            if source == "real" and not control.hardware_available:
                raise ValueError("Resetting to the real position requires a connected ESP32")
            positions = (
                control.targets.copy()
                if source == "target"
                else control.feedback()["position"]
                if source == "real"
                else None
            )
            control.stop_motors()
            await asyncio.to_thread(control.simulation.reset, positions)
            control.record_event("simulation_reset", source=source, positions=positions)
        elif kind == "get_simulation":
            await self.send(
                websocket,
                {
                    "type": "simulation_state",
                    "simulation": control.simulation.snapshot() if control.simulation else None,
                },
            )
        elif kind == "start_experiment":
            if not control.execution_state()["running"]:
                raise ValueError("Start execution before running a test")
            previous_targets = control.targets.copy()
            try:
                control.start_profile(int(data.get("motor", 0)), data.get("profile"))
                control.start_recording()
            except (ValueError, OSError):
                control.test_profile_active = control.test_running = False
                control.targets[:] = previous_targets
                raise
            await self.send(
                websocket, {"type": "test_status", "running": True, "status": "recording"}
            )
        elif kind == "stop":
            control.stop_motors()
        elif kind in ("start_test", "stop_test"):
            if kind == "start_test":
                control.start_recording()
            else:
                control.stop_recording()
            await self.send(
                websocket,
                {
                    "type": "test_status",
                    "running": control.test_running,
                    "status": "recording" if control.test_running else "ready",
                },
            )
        elif kind == "get_test_data":
            await self.send(websocket, {"type": "test_data", "data": control.test_data})

    async def endpoint(self, websocket: WebSocket):
        await websocket.accept()
        self.clients.add(websocket)
        await self.send(
            websocket, {"type": "welcome", "protocol": 2, "session_id": self.session_id(websocket)}
        )
        gripper_task = None
        try:
            while True:
                message = await websocket.receive_text()
                data = None
                try:
                    data = json.loads(message)
                    if not isinstance(data, dict):
                        raise ValueError("The message must be a JSON object")
                    if data.get("type") == "set_gripper":
                        self.authorize(websocket, data)
                        if gripper_task is not None and not gripper_task.done():
                            await self.send(
                                websocket,
                                {
                                    "type": "gripper_ack",
                                    "request_id": data.get("request_id"),
                                    "ok": False,
                                    "motion_complete": False,
                                    "error": "Gripper command already in progress",
                                },
                            )
                        else:
                            gripper_task = asyncio.create_task(
                                self.handle_gripper(
                                    websocket,
                                    data,
                                    context=(self.control.activation_epoch, self.owner),
                                )
                            )
                    else:
                        await self.dispatch(websocket, data)
                except (ValueError, TypeError, OverflowError, OSError) as exc:
                    await self.send(
                        websocket,
                        {
                            "type": "error",
                            "error": str(exc),
                            "command": data.get("type") if isinstance(data, dict) else None,
                            "request_id": data.get("request_id")
                            if isinstance(data, dict)
                            else None,
                        },
                    )
                    continue
                await self.send(websocket, self.control.feedback())
        except WebSocketDisconnect:
            logger.info("WebSocket desconectado")
        except Exception:
            logger.exception("Erro no WebSocket")
        finally:
            self.clients.discard(websocket)
            if self.owner is websocket:
                self.control.stop_motors("Operator disconnected")
                self.release_owner()
            self.sessions.pop(websocket, None)
            if gripper_task is not None:
                gripper_task.cancel()
                await asyncio.gather(gripper_task, return_exceptions=True)

    async def broadcast_feedback(self):
        async def send_feedback(client, payload):
            try:
                # A slow client must not block telemetry for every other one.
                await asyncio.wait_for(client.send_text(payload), timeout=1.0)
            except Exception:
                self.clients.discard(client)

        while True:
            self.expire_owner()
            if self.clients:
                try:
                    payload = json.dumps(self.control.feedback(), allow_nan=False)
                except Exception as exc:
                    self.control.warn("Feedback broadcaster", exc)
                    payload = json.dumps(
                        {
                            "type": "warning",
                            "warning": {
                                "component": "Feedback broadcaster",
                                "message": str(exc),
                                "code": "feedback_error",
                                "severity": "warning",
                            },
                        }
                    )
                await asyncio.gather(
                    *(send_feedback(client, payload) for client in list(self.clients))
                )
            await asyncio.sleep(FEEDBACK_INTERVAL)
