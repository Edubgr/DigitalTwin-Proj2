"""Read-only regression probes with fake hardware; no serial port is opened."""

import asyncio
import json
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "moveit_bridge"))

from control import RobotControl
from fastapi import WebSocketDisconnect
from moveit_bridge.http_api import Handler
from serial_manager import ESP32Serial
from simulation.service import SimulationService
from websocket_api import RobotWebSocket


def fake_hardware(time_fn=None):
    esp = ESP32Serial(time_fn=time_fn)
    esp.serial = MagicMock()
    esp.serial.is_open = True
    esp.serial.write.side_effect = lambda payload: len(payload)
    esp.running = True
    return esp


def packet(esp, seq, device_ms=0):
    values = ",".join(map(str, esp.command))
    esp._process_data(f"FB2,{seq},{device_ms},2048,2048,2048,{esp.last_command_id},{values},0")


async def serial_checks():
    clock = [100.0]
    esp = fake_hardware(lambda: clock[0])
    control = RobotControl(esp)
    initial = control.feedback()["robot"]
    packet(esp, 1)
    clock[0] += 60
    stale = control.feedback()["robot"]
    clock[0] = 100
    packet(esp, 2, 10)
    control.enable()
    first = [control.motor_command(i, value) for i, value in enumerate(control.targets)]
    esp.serial.write.side_effect = lambda payload: 0
    with patch("serial_manager.logger.error"):
        try:
            esp.send_command(120, -80, 40)
        except ConnectionError:
            pass
    rejected = esp.command == [0, 0, 0] and not esp.ready
    esp.serial.write.side_effect = lambda payload: len(payload)
    task = asyncio.create_task(control.run())
    await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    result = {
        "valid_before_first_FB": initial,
        "valid_after_60s_without_FB": stale,
        "partial_write_rejected": rejected,
        "first_pwm_on_arm": first,
        "controller_stopped_on_io_fault": not control.control_enabled,
    }
    esp.close()
    return result


async def observer_check():
    esp = fake_hardware()
    esp.wait_armed = lambda: None
    packet(esp, 1)
    control = RobotControl(esp)
    api = RobotWebSocket(control, Path("unused-audit-pid.json"))
    owner, observer = AsyncMock(), AsyncMock()
    await api.dispatch(owner, {"type": "enable_pid"})
    observer.receive_text.side_effect = WebSocketDisconnect()
    await api.endpoint(observer)
    preserved = control.control_enabled and api.owner is owner
    owner.receive_text.side_effect = WebSocketDisconnect()
    await api.endpoint(owner)
    result = {
        "observer_preserves_execution": preserved,
        "owner_disconnect_stops_execution": not control.control_enabled,
    }
    esp.close()
    return result


async def slow_serial_check():
    esp = fake_hardware()
    boot = time.perf_counter()
    packet(esp, 1)

    def slow_write(payload):
        time.sleep(0.06)
        return len(payload)

    esp.serial.write.side_effect = slow_write
    simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
    simulation.initialize()
    for seq in range(2, 5):
        packet(esp, seq, int((time.perf_counter() - boot) * 1000))
    control = RobotControl(esp)
    control.attach_simulation(simulation)
    control.start_execution("both")
    start = time.perf_counter()
    samples, seq = [], 4
    task = asyncio.create_task(control.run())
    simulation_start = 0
    try:
        while control.arming and time.perf_counter() - start < 1:
            seq += 1
            packet(esp, seq, int((time.perf_counter() - boot) * 1000))
            await asyncio.sleep(0.005)
        if not control.control_enabled:
            raise RuntimeError(control.execution_state()["warnings"])
        start = time.perf_counter()
        simulation_start = simulation.snapshot()["time"]
        while time.perf_counter() - start < 0.3:
            seq += 1
            packet(esp, seq, int((time.perf_counter() - boot) * 1000))
            samples.append(time.perf_counter())
            await asyncio.sleep(0.005)
    finally:
        elapsed = time.perf_counter() - start
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        control.stop_motors()
        esp.close()
    return {
        "injected_write_ms": 60,
        "max_heartbeat_gap_ms": round(
            max(b - a for a, b in zip(samples, samples[1:], strict=False)) * 1000, 2
        ),
        "wall_seconds": round(elapsed, 3),
        "simulation_seconds": round(simulation.snapshot()["time"] - simulation_start, 3),
    }


async def main():
    handler = object.__new__(Handler)
    handler.path = "/health"
    handler.bridge = MagicMock()
    handler.bridge.ik_client.service_is_ready.return_value = False
    handler.bridge.plan_client.service_is_ready.return_value = False
    handler._send = MagicMock()
    handler.do_GET()
    print(
        json.dumps(
            {
                "serial": await serial_checks(),
                "ownership": await observer_check(),
                "slow_serial": await slow_serial_check(),
                "ros_unready_reported_unready": not handler._send.call_args.args[1]["ok"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
