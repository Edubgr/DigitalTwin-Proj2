"""Presence pauses preserve active runs; faults/STOP never restart them."""

from unittest.mock import MagicMock

import pytest

from control import RobotControl


def test_api_defers_path_and_unsent_gripper_steps_during_pause(tmp_path):
    import asyncio
    import json
    from unittest.mock import AsyncMock
    from websocket_api import RobotWebSocket

    async def scenario():
        control, esp, telemetry, sensor = fixture()
        control.update_proximity_interlock(telemetry, 10)
        path = control.physical.path
        api = RobotWebSocket(control, tmp_path / "pid.json")
        socket = AsyncMock()
        await api.dispatch(socket, {"type": "start_real_trajectory", "request_id": "path-step"})
        response = json.loads(socket.send_text.call_args.args[0])
        assert response["type"] == "physical_deferred"
        assert response["request_id"] == "path-step"
        assert control.physical.path is path and control.proximity_paused
        await api.handle_gripper(
            socket, {"mode": "run", "closed": True, "request_id": "gripper-step"}
        )
        response = json.loads(socket.send_text.call_args.args[0])
        assert response["deferred"] is True
        esp.set_servo.assert_not_called()

    asyncio.run(scenario())


def fixture():
    sensor = {
        "available": True,
        "valid": True,
        "kind": "infrared",
        "state": "blocked",
        "latched": True,
        "clear_remaining_ms": 2000,
    }
    telemetry = {"valid": True, "position": [2048] * 3, "boot_id": 1, "proximity": sensor}
    esp = MagicMock()
    esp.connected = esp.ready = True
    esp.get_feedback.return_value = telemetry
    control = RobotControl(esp)
    control.control_enabled = True
    control.targets[:] = [120, 130, 140]
    control.physical.arm([90] * 3)
    control.physical.path = object()
    control.physical.phase = "playing"
    control.physical.started_at = 8
    return control, esp, telemetry, sensor


def test_pause_preserves_path_and_resumes_only_after_board_clearance_and_ack(monkeypatch):
    control, esp, telemetry, sensor = fixture()
    path = control.physical.path
    control.update_proximity_interlock(telemetry, 10)
    assert control.proximity_paused and control.control_enabled
    assert control.physical.phase == "paused" and control.physical.path is path
    esp.request_stop.assert_called_once()
    for remaining in (2000, 1000, 1):
        sensor["clear_remaining_ms"] = remaining
        control.update_proximity_interlock(telemetry, 11)
        esp.arm_control.assert_not_called()
    sensor.update(state="clear", clear_remaining_ms=0)
    control.update_proximity_interlock(telemetry, 12)
    esp.arm_control.assert_called_once()
    assert control.arming and control.proximity_paused
    assert control.targets == [120, 130, 140]
    sensor["latched"] = False
    monkeypatch.setattr("control.time.perf_counter", lambda: 13)
    control.finish_arming(hold_current=False)
    assert not control.proximity_paused and not control.arming
    assert control.physical.path is path and control.physical.phase == "playing"
    assert control.physical.started_at == 11  # Paused 10..13; no trajectory time skipped.
    assert control.physical.velocity == [0, 0, 0]
    assert control.targets == [120, 130, 140]


def test_new_obstacle_interrupts_resume_handshake():
    control, esp, telemetry, sensor = fixture()
    control.update_proximity_interlock(telemetry, 10)
    sensor.update(state="clear", clear_remaining_ms=0)
    control.update_proximity_interlock(telemetry, 12)
    assert control.proximity_resuming
    sensor.update(state="blocked", clear_remaining_ms=2000)
    control.update_proximity_interlock(telemetry, 12.01)
    assert control.proximity_paused and not control.proximity_resuming and not control.arming
    assert esp.request_stop.call_count == 2


@pytest.mark.parametrize("fault", ["sensor", "fb2", "boot", "unavailable"])
def test_fault_during_pause_cancels_without_resume(fault):
    control, esp, telemetry, sensor = fixture()
    control.update_proximity_interlock(telemetry, 10)
    if fault == "sensor":
        sensor["valid"] = False
    if fault == "fb2":
        telemetry["valid"] = False
    if fault == "boot":
        telemetry["boot_id"] = 2
    if fault == "unavailable":
        sensor["available"] = False
    control.update_proximity_interlock(telemetry, 11)
    assert not control.control_enabled and not control.proximity_paused
    assert control.physical.phase == "cancelled"
    sensor.update(valid=True, available=True, state="clear", clear_remaining_ms=0)
    telemetry["valid"] = True
    control.update_proximity_interlock(telemetry, 15)
    esp.arm_control.assert_not_called()


def test_manual_stop_cancels_pending_automatic_resume():
    control, esp, telemetry, sensor = fixture()
    control.update_proximity_interlock(telemetry, 10)
    control.stop_motors("Manual STOP")
    sensor.update(state="clear", clear_remaining_ms=0)
    control.update_proximity_interlock(telemetry, 20)
    assert not control.control_enabled and control.physical.path is None
    esp.arm_control.assert_not_called()


def test_old_ir_firmware_cannot_trigger_automatic_resume():
    control, esp, telemetry, sensor = fixture()
    control.update_proximity_interlock(telemetry, 10)
    sensor.update(state="clear", clear_remaining_ms=None)
    control.update_proximity_interlock(telemetry, 12)
    assert not control.control_enabled
    esp.arm_control.assert_not_called()


def test_queued_pwm_is_invalidated_when_presence_pauses_run():
    control, esp, telemetry, sensor = fixture()
    control.queue_real_command([80, 80, 80])
    allowed = esp.request_command.call_args.kwargs["allowed"]
    assert allowed()
    control.update_proximity_interlock(telemetry, 10)
    assert not allowed()
