import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import main
import pytest
import serial
from config import SETTLING_CYCLES
from control import RobotControl
from fastapi.testclient import TestClient
from pid_config import load_pid_config, pid_snapshot, save_pid_config
from serial_manager import ESP32Serial, MovingAverage
from websocket_api import RobotWebSocket


@pytest.fixture
def robot():
    esp = MagicMock()
    esp.connected = esp.ready = True
    esp.get_feedback.return_value = {
        "position": [2048] * 3,
        "command": [0] * 3,
        "servo": None,
        "valid": True,
    }
    return RobotControl(esp)


def test_control_hysteresis_requires_consecutive_release_cycles(robot):
    robot.targets[0] = 90
    for _ in range(SETTLING_CYCLES - 1):
        assert robot.motor_command(0, 80) == 0
    assert robot.motor_command(0, 89) == 0
    for _ in range(SETTLING_CYCLES - 1):
        assert robot.motor_command(0, 80) == 0
    assert robot.motor_command(0, 80) >= 60
    assert robot.motor_command(0, 90) == 0
    assert robot.motor_stopped[0]


def test_stop_resets_each_motor_and_enable_clears_settling(robot):
    robot.enable()
    robot.motor_settling[:] = [10, 10, 10]
    robot.stop_motors()
    assert not robot.control_enabled
    assert robot.motor_stopped == [True] * 3
    robot.esp32.request_stop.assert_called_once()
    robot.enable()
    assert robot.motor_stopped == [False] * 3
    assert robot.motor_settling == [0] * 3


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "invalid", True])
def test_invalid_target_does_not_mutate_control(robot, value):
    with pytest.raises((ValueError, TypeError)):
        robot.set_target(0, value)
    assert robot.targets == [0, 0, 0]


def test_invalid_bulk_targets_are_atomic(robot, tmp_path):
    api = RobotWebSocket(robot, tmp_path / "pid.json")
    with pytest.raises(ValueError):
        asyncio.run(api.dispatch(AsyncMock(), {"type": "set_targets", "targets": [90, "bad", 30]}))
    assert robot.targets == [0, 0, 0]


def test_corrupt_pid_document_does_not_partially_apply(robot, tmp_path):
    path = tmp_path / "pid.json"
    path.write_text(json.dumps({"motor_0": {"kp": 10}, "motor_1": {"ki": "bad"}}))
    before = pid_snapshot(robot.pid)
    load_pid_config(path, robot.pid)
    assert pid_snapshot(robot.pid) == before


def test_failed_atomic_save_preserves_previous_document(robot, tmp_path):
    path = tmp_path / "pid.json"
    path.write_text("original")
    with (
        patch("pid_config.os.replace", side_effect=OSError("disk failure")),
        pytest.raises(OSError),
    ):
        save_pid_config(path, robot.pid)
    assert path.read_text() == "original"
    assert list(tmp_path.iterdir()) == [path]


def test_failed_pid_save_rolls_back_runtime_gains(robot, tmp_path):
    api = RobotWebSocket(robot, tmp_path / "pid.json")
    before = pid_snapshot(robot.pid)
    with (
        patch("websocket_api.save_pid_config", side_effect=OSError("disk failure")),
        pytest.raises(OSError),
    ):
        asyncio.run(api.set_pid(AsyncMock(), {"kp": 50}))
    assert pid_snapshot(robot.pid) == before


@pytest.mark.parametrize(
    "message", ["[]", "null", "1", "{", '{"type":"set_target","target":"bad"}']
)
def test_invalid_websocket_message_does_not_disconnect_or_stop(robot, tmp_path, message):
    from fastapi import WebSocketDisconnect

    websocket = AsyncMock()
    count = 0

    async def receive():
        nonlocal count
        count += 1
        if count == 1:
            return message
        if count == 2:
            return '{"type":"set_target","motor":0,"target":45}'
        assert robot.targets[0] == 45
        raise WebSocketDisconnect()

    websocket.receive_text.side_effect = receive
    robot.feedback = MagicMock(return_value={})
    api = RobotWebSocket(robot, tmp_path / "pid.json")
    asyncio.run(api.endpoint(websocket))
    assert any(
        json.loads(call.args[0])["type"] == "error" for call in websocket.send_text.call_args_list
    )
    assert not api.clients


def test_serial_read_failure_can_reconnect():
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()
    esp.serial.in_waiting = 1
    esp.serial.read.side_effect = serial.SerialException("lost connection")
    replacement = MagicMock()

    def feedback_read(*args):
        esp.running = False
        return b"FB,100,200,300\n"

    replacement.in_waiting = 1
    replacement.read.side_effect = feedback_read
    with (
        patch("serial_manager.serial.Serial", return_value=replacement) as connect,
        patch.object(esp._closing, "wait", return_value=False),
    ):
        esp._read_loop()
    connect.assert_called_once()
    assert esp.position == [100, 200, 300]


def test_serial_shutdown_prevents_reconnection():
    esp = ESP32Serial()
    esp._closing.set()
    with patch("serial_manager.serial.Serial") as connect:
        assert not esp._try_reconnect()
    connect.assert_not_called()


@pytest.mark.parametrize("window", [0, -1, 1.5])
def test_filter_rejects_invalid_window(window):
    with pytest.raises(ValueError):
        MovingAverage(window)


def test_pages_and_extracted_assets_are_served():
    client = TestClient(main.app)
    for route in ("/", "/urdf", "/robot"):
        response = client.get(route)
        assert response.status_code == 200
        assert "/static/" in response.text
    for asset in (
        "css/index.css",
        "css/urdf.css",
        "js/viewer/app.js",
        "js/dashboard/connection.js",
    ):
        assert client.get(f"/static/{asset}").status_code == 200
    assert client.get("/assets/meshes/missing.stl").status_code == 404


def test_lifespan_loads_pid_even_when_serial_is_offline():
    with (
        patch.object(main.esp32, "connect", side_effect=serial.SerialException("offline")),
        patch.object(main.esp32, "close"),
        patch("main.load_pid_config") as load,
    ):
        with TestClient(main.app) as client:
            assert client.get("/").status_code == 200
        load.assert_any_call(main.PID_CONFIG_PATH, main.control.pid)
        load.assert_any_call(main.PHYSICAL_PID_CONFIG_PATH, main.control.physical_pid)
        assert load.call_count == 2
