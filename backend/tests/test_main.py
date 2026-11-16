import asyncio
import json
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main
from control import adc_to_degree
from pid_config import load_pid_config, save_pid_config

pid = main.control.pid


@pytest.fixture(autouse=True)
def restore_pid_state():
    gains = [(controller.kp, controller.ki, controller.kd) for controller in pid]
    yield
    for controller, (kp, ki, kd) in zip(pid, gains, strict=True):
        controller.kp, controller.ki, controller.kd = kp, ki, kd
        controller.reset()


# ============================================================
# ADC_TO_DEGREE
# ============================================================


def test_adc_max_gives_zero_degrees():
    assert adc_to_degree(4095) == 0.0


def test_adc_min_gives_180_degrees():
    assert adc_to_degree(0) == 180.0


def test_adc_midpoint():
    result = adc_to_degree(2047)
    assert 89.0 < result < 91.0


def test_adc_zero_clamped():
    assert adc_to_degree(-100) == 180.0


def test_adc_4095_clamped():
    assert adc_to_degree(5000) == 0.0


def test_adc_linear_mapping():
    adc_25 = adc_to_degree(1023)
    assert 134.0 < adc_25 < 136.0

    adc_75 = adc_to_degree(3071)
    assert 44.0 < adc_75 < 46.0


def test_adc_negative_clamped():
    assert adc_to_degree(-1) == 180.0


def test_adc_above_max_clamped():
    assert adc_to_degree(4096) == 0.0


# ============================================================
# PID PERSISTENCE
# ============================================================


def test_save_and_load_pid_config(tmp_path):
    config_path = tmp_path / "pid_config.json"

    with patch("main.PID_CONFIG_PATH", config_path):
        pid[0].kp = 3.5
        pid[0].ki = 0.1
        pid[0].kd = 0.05

        pid[1].kp = 4.0
        pid[1].ki = 0.2
        pid[1].kd = 0.03

        pid[2].kp = 2.5
        pid[2].ki = 0.0
        pid[2].kd = 0.01

        save_pid_config(main.PID_CONFIG_PATH, pid)

        assert config_path.exists()

        pid[0].kp = 1.0
        pid[0].ki = 0.0
        pid[0].kd = 0.0

        load_pid_config(main.PID_CONFIG_PATH, pid)

        assert pid[0].kp == 3.5
        assert pid[0].ki == 0.1
        assert pid[0].kd == 0.05

        assert pid[1].kp == 4.0
        assert pid[1].ki == 0.2
        assert pid[1].kd == 0.03

        assert pid[2].kp == 2.5
        assert pid[2].ki == 0.0
        assert pid[2].kd == 0.01


def test_load_pid_config_no_file(tmp_path):
    config_path = tmp_path / "nonexistent.json"

    with patch("main.PID_CONFIG_PATH", config_path):
        original_kp = pid[0].kp

        load_pid_config(main.PID_CONFIG_PATH, pid)

        assert pid[0].kp == original_kp


def test_load_pid_config_corrupt_file(tmp_path):
    config_path = tmp_path / "corrupt.json"
    config_path.write_text("not valid json {{{")

    with patch("main.PID_CONFIG_PATH", config_path):
        original_kp = pid[0].kp

        load_pid_config(main.PID_CONFIG_PATH, pid)

        assert pid[0].kp == original_kp


def test_background_service_recovers_without_stopping_motors():
    async def scenario():
        recovered = asyncio.Event()
        calls = 0

        async def service():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("Injected service failure")
            recovered.set()
            await asyncio.Future()

        with (
            patch.object(main.control, "warn") as warn,
            patch.object(main.control, "stop_motors") as stop,
        ):
            task = asyncio.create_task(main.supervise("Test component", service))
            try:
                await asyncio.wait_for(recovered.wait(), 2)
                assert calls == 2
                assert warn.call_args.args[0] == "Test component"
                assert "test_main.py:" in warn.call_args.kwargs["location"]
                stop.assert_not_called()
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_save_pid_config_format(tmp_path):
    config_path = tmp_path / "pid_config.json"

    with patch("main.PID_CONFIG_PATH", config_path):
        pid[0].kp = 1.5
        pid[0].ki = 0.0
        pid[0].kd = 0.02

        pid[1].kp = 2.0
        pid[1].ki = 0.1
        pid[1].kd = 0.03

        pid[2].kp = 3.0
        pid[2].ki = 0.2
        pid[2].kd = 0.04

        save_pid_config(main.PID_CONFIG_PATH, pid)

        with open(config_path) as f:
            data = json.load(f)

        assert "motor_0" in data
        assert "motor_1" in data
        assert "motor_2" in data

        assert data["motor_0"]["kp"] == 1.5
        assert data["motor_1"]["ki"] == 0.1
        assert data["motor_2"]["kd"] == 0.04


@pytest.mark.parametrize("closed", [False, True])
def test_gripper_correlated_ack(closed):
    websocket = AsyncMock()
    with (
        patch.object(main.control, "control_enabled", True),
        patch.object(main.control, "esp32") as esp,
    ):
        esp.set_servo.return_value = closed
        asyncio.run(
            main.websocket_api.handle_gripper(
                websocket, {"closed": closed, "mode": "run", "request_id": "request-42"}
            )
        )
        esp.set_servo.assert_called_once()
    result = json.loads(websocket.send_text.call_args.args[0])
    assert result == {
        "type": "gripper_ack",
        "request_id": "request-42",
        "ok": True,
        "closed": closed,
        "motion_complete": False,
    }


@pytest.mark.parametrize("closed", [None, 0, 1, "false", [], {}])
def test_gripper_rejects_invalid_closed(closed):
    websocket = AsyncMock()
    with (
        patch.object(main.control, "control_enabled", True),
        patch.object(main.control, "esp32") as esp,
    ):
        asyncio.run(
            main.websocket_api.handle_gripper(
                websocket, {"closed": closed, "mode": "run", "request_id": "bad"}
            )
        )
        esp.set_servo.assert_not_called()
    result = json.loads(websocket.send_text.call_args.args[0])
    assert result["ok"] is False
    assert result["request_id"] == "bad"
    assert "boolean" in result["error"]


@pytest.mark.parametrize(
    "enabled,mode", [(False, "run"), (True, "mirror"), (True, "simulation"), (True, None)]
)
def test_gripper_requires_run(enabled, mode):
    websocket = AsyncMock()
    with (
        patch.object(main.control, "control_enabled", enabled),
        patch.object(main.control, "esp32") as esp,
    ):
        asyncio.run(main.websocket_api.handle_gripper(websocket, {"closed": True, "mode": mode}))
        esp.set_servo.assert_not_called()
    assert json.loads(websocket.send_text.call_args.args[0])["ok"] is False


@pytest.mark.parametrize(
    "error", [ConnectionError("offline"), TimeoutError("timeout"), RuntimeError("busy")]
)
def test_gripper_reports_serial_errors(error):
    websocket = AsyncMock()
    with (
        patch.object(main.control, "control_enabled", True),
        patch.object(main.control, "esp32") as esp,
    ):
        esp.set_servo.side_effect = error
        asyncio.run(
            main.websocket_api.handle_gripper(
                websocket, {"closed": True, "mode": "run", "request_id": "failure"}
            )
        )
    result = json.loads(websocket.send_text.call_args.args[0])
    assert result["ok"] is False
    assert result["error"] == str(error)
    assert result["request_id"] == "failure"
    assert result["motion_complete"] is False


def test_websocket_stop_remains_responsive_during_gripper_ack():
    from fastapi import WebSocketDisconnect

    async def scenario():
        started = asyncio.Event()
        cancelled = asyncio.Event()
        websocket = AsyncMock()
        count = 0

        async def pending_gripper(ws, data, *, context=None):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def receive():
            nonlocal count
            count += 1
            if count == 1:
                return json.dumps({"type": "set_gripper", "closed": True, "mode": "run"})
            if count == 2:
                await started.wait()
                return json.dumps({"type": "stop"})
            assert stop.called
            raise WebSocketDisconnect()

        websocket.receive_text.side_effect = receive
        with (
            patch.object(main.websocket_api, "handle_gripper", pending_gripper),
            patch.object(main.control, "stop_motors") as stop,
            patch.object(main.control, "feedback", return_value={}),
            patch.object(main.websocket_api, "clients", set()),
        ):
            await asyncio.wait_for(main.websocket_api.endpoint(websocket), timeout=1)
        assert cancelled.is_set()

    asyncio.run(scenario())


def test_queued_gripper_cannot_execute_in_a_new_run():
    websocket = AsyncMock()
    with (
        patch.object(main.control, "control_enabled", True),
        patch.object(main.control, "esp32") as esp,
    ):
        asyncio.run(
            main.websocket_api.handle_gripper(
                websocket,
                {"closed": True, "mode": "run", "request_id": "old-run"},
                context=(main.control.activation_epoch - 1, main.websocket_api.owner),
            )
        )
        esp.set_servo.assert_not_called()
    result = json.loads(websocket.send_text.call_args.args[0])
    assert not result["ok"] and result["error"] == "RUN interrupted"
