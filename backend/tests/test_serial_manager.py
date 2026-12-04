import os
import sys
import threading
from unittest.mock import MagicMock, patch

import pytest
import serial

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from serial_manager import ESP32Serial, MovingAverage


def test_proximity_frames_display_unknown_distance_and_expire():
    now = [10.0]
    esp = ESP32Serial(time_fn=lambda: now[0])
    esp.running = True
    esp.serial = MagicMock(is_open=True)
    assert esp.get_feedback()["proximity"]["state"] == "unavailable"
    esp._process_data("PROX1,0,1,-1,10")
    assert esp.get_feedback()["proximity"]["state"] == "unknown"
    assert esp.get_feedback()["proximity"]["distance_mm"] is None
    esp._process_data("PROX1,2,1,150,5")
    sensor = esp.get_feedback()["proximity"]
    assert sensor["valid"] and sensor["distance_mm"] == 150 and sensor["latched"]
    esp._process_data("PROX1,1,1,300,5")
    assert esp.get_feedback()["proximity"]["state"] == "clear"
    now[0] += 0.2
    sensor = esp.get_feedback()["proximity"]
    assert sensor["state"] == "stale" and sensor["distance_mm"] is None
    esp._invalidate()
    assert esp.get_feedback()["proximity"]["state"] == "unavailable"


def test_infrared_telemetry_has_no_distance_and_requires_explicit_rearm():
    esp = ESP32Serial(time_fn=lambda: 10.0)
    esp.running = True
    esp.serial = MagicMock(is_open=True)
    esp.serial.write.return_value = 6
    esp._process_data("FB2,1,100,2048,2048,2048,0,0,0,0,0")
    esp._process_data("IR1,2,1,-1,0")
    assert not esp.ready
    assert esp.get_feedback()["proximity"]["kind"] == "infrared"
    assert esp.get_feedback()["proximity"]["distance_mm"] is None
    esp._process_data("IR1,1,1,-1,0")
    assert esp.ready
    esp.serial.write.assert_not_called()
    esp.arm_control()
    esp.serial.write.assert_called_once_with(b"REARM\n")
    assert not esp.armed_confirmed
    previous = esp.proximity.copy()
    esp._process_data("IR1,1,0,300,0")
    assert esp.proximity == previous


def test_infrared_clearance_countdown_is_parsed_and_validated():
    esp = ESP32Serial(time_fn=lambda: 10.0)
    esp.running = True
    esp.serial = MagicMock(is_open=True)
    esp._process_data("FB2,1,100,2048,2048,2048,0,0,0,0,0")
    esp._process_data("IR1,2,1,-1,0,1500")
    sensor = esp.proximity_snapshot()
    assert sensor["clear_remaining_ms"] == 1500
    assert sensor["state"] == "blocked"
    previous = esp.proximity.copy()
    esp._process_data("IR1,1,1,-1,0,-1")
    assert esp.proximity == previous
    esp._process_data("IR1,1,1,-1,0,2001")
    assert esp.proximity == previous
    esp._process_data("IR1,1,1,-1,0,0")
    assert esp.ready and esp.proximity_snapshot()["clear_remaining_ms"] == 0


def test_proximity_rearm_only_on_explicit_arming_with_clear_fresh_sensor():
    now = [10.0]
    esp = ESP32Serial(time_fn=lambda: now[0])
    esp.running = True
    esp.serial = MagicMock(is_open=True)
    esp.serial.write.return_value = 6
    esp._process_data("FB2,1,100,2048,2048,2048,0,0,0,0,0")
    esp._process_data("PROX1,0,1,-1,0")
    assert not esp.ready
    with pytest.raises(ConnectionError):
        esp.arm_control()
    esp.serial.write.assert_not_called()
    esp._process_data("PROX1,1,1,300,0")
    assert esp.ready
    esp.serial.write.assert_not_called()
    esp.arm_control()
    esp.serial.write.assert_called_once_with(b"REARM\n")
    esp._armed_samples = esp._sample_times.maxlen
    assert not esp.armed_confirmed
    esp._process_data("PROX1,1,0,300,0")
    assert esp.armed_confirmed
    now[0] += 0.2
    assert not esp.ready


@pytest.mark.parametrize(
    "line",
    [
        "PROX1,3,1,100,0",
        "PROX1,1,4,300,0",
        "PROX1,1,1,-1,0",
        "PROX1,0,1,10,0",
        "PROX1,1,1,300,-1",
        "PROX1,bad",
    ],
)
def test_invalid_proximity_packets_are_not_shown_as_valid(line):
    esp = ESP32Serial()
    esp._process_data(line)
    assert esp.invalid_frames == 1
    assert not esp.get_feedback()["proximity"]["available"]


def test_open_usb_port_without_bytes_triggers_reconnect():
    now = [0.0]
    esp = ESP32Serial(time_fn=lambda: now[0])
    esp.running = True
    esp.serial = MagicMock()
    esp.serial.in_waiting = 0

    def silent_read(size):
        now[0] += 0.3
        return b""

    esp.serial.read.side_effect = silent_read
    esp._try_reconnect = MagicMock(return_value=False)
    esp._read_loop()
    esp._try_reconnect.assert_called_once()
    assert not esp.running
    assert "stalled" in esp.last_error


def test_continuing_serial_bytes_refresh_idle_deadline():
    now = [0.0]
    esp = ESP32Serial(time_fn=lambda: now[0])
    esp.running = True
    esp.serial = MagicMock()
    esp.serial.in_waiting = 1

    def live_read(size):
        now[0] += 0.6
        if now[0] >= 2.4:
            esp.running = False
        return b"FB,2048,2048,2048\n"

    esp.serial.read.side_effect = live_read
    esp._try_reconnect = MagicMock()
    esp._read_loop()
    esp._try_reconnect.assert_not_called()
    assert esp.received_at == pytest.approx(2.4)


# ============================================================
# MOVING AVERAGE
# ============================================================


def test_moving_average_single_value():
    ma = MovingAverage(window=5)
    assert ma.update(100) == 100.0


def test_moving_average_constant_values():
    ma = MovingAverage(window=5)
    for _ in range(10):
        result = ma.update(200)
    assert result == 200.0


def test_moving_average_smoothing():
    ma = MovingAverage(window=4)
    values = [100, 110, 100, 110]
    results = [ma.update(v) for v in values]

    assert results[0] == 100.0
    assert results[1] == 105.0
    assert results[2] == pytest.approx(103.33, rel=1e-2)
    assert results[3] == 105.0


def test_moving_average_window_limit():
    ma = MovingAverage(window=3)
    ma.update(10)
    ma.update(20)
    ma.update(30)
    result = ma.update(40)

    assert result == 30.0


def test_moving_average_reset():
    ma = MovingAverage(window=5)
    ma.update(100)
    ma.update(200)
    ma.reset()
    result = ma.update(50)

    assert result == 50.0


def test_moving_average_partial_window():
    ma = MovingAverage(window=10)
    ma.update(100)
    ma.update(200)

    assert ma.update(300) == 200.0


# ============================================================
# INIT
# ============================================================


def test_default_params():
    esp = ESP32Serial()
    assert esp.port == "COM7"
    assert esp.baudrate == 115200
    assert esp.serial is None
    assert esp.running is False


def test_custom_params():
    esp = ESP32Serial(port="COM3", baudrate=9600)
    assert esp.port == "COM3"
    assert esp.baudrate == 9600


def test_initial_state():
    esp = ESP32Serial()
    assert esp.position == [0, 0, 0]
    assert esp.command == [0, 0, 0]


# ============================================================
# GET_FEEDBACK
# ============================================================


def test_get_feedback_returns_copies():
    esp = ESP32Serial()
    fb1 = esp.get_feedback()
    fb2 = esp.get_feedback()

    assert fb1 is not fb2
    assert fb1["position"] == fb2["position"]
    assert fb1["command"] == fb2["command"]


def test_get_feedback_thread_safe():
    esp = ESP32Serial()
    results = []

    def reader():
        for _ in range(100):
            results.append(esp.get_feedback())

    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 400


# ============================================================
# SEND_COMMAND
# ============================================================


@patch("serial_manager.serial.Serial")
def test_send_command_no_serial(mock_serial_class):
    esp = ESP32Serial()
    esp.send_command(100, -50, 200)

    assert esp.command == [0, 0, 0]


@patch("serial_manager.serial.Serial")
def test_send_command_clamps_values(mock_serial_class):
    esp = ESP32Serial()
    mock_serial = MagicMock()
    mock_serial.write.side_effect = lambda payload: len(payload)
    esp.serial = mock_serial

    esp.send_command(300, -300, 0)

    mock_serial.write.assert_called_once()
    sent = mock_serial.write.call_args[0][0]
    assert sent == b"CMD,255,-255,0\n"


@patch("serial_manager.serial.Serial")
def test_send_command_stores_commands(mock_serial_class):
    esp = ESP32Serial()
    esp.serial = MagicMock()
    esp.serial.write.side_effect = lambda payload: len(payload)

    esp.send_command(100, -50, 200)

    assert esp.command == [100, -50, 200]


@patch("serial_manager.serial.Serial")
def test_send_command_converts_to_int(mock_serial_class):
    esp = ESP32Serial()
    esp.serial = MagicMock()
    esp.serial.write.side_effect = lambda payload: len(payload)

    esp.send_command(100.7, -50.3, 200.9)

    assert esp.command == [100, -50, 200]


# ============================================================
# STOP
# ============================================================


@patch("serial_manager.serial.Serial")
def test_stop_sends_zero_command(mock_serial_class):
    esp = ESP32Serial()
    esp.serial = MagicMock()
    esp.serial.write.side_effect = lambda payload: len(payload)

    esp.stop()

    esp.serial.write.assert_called_once_with(b"CMD,0,0,0\n")
    assert esp.command == [0, 0, 0]


@patch("serial_manager.serial.Serial")
def test_stop_no_serial(mock_serial_class):
    esp = ESP32Serial()
    esp.stop()

    assert esp.command == [0, 0, 0]


# ============================================================
# PROCESS_DATA
# ============================================================


def test_process_data_valid_feedback():
    esp = ESP32Serial()
    esp._process_data("FB,1024,2048,3072")

    assert esp.position == [1024, 2048, 3072]


def test_process_data_ignores_non_fb():
    esp = ESP32Serial()
    esp._process_data("CMD,100,200,300")

    assert esp.position == [0, 0, 0]


def test_process_data_wrong_length():
    esp = ESP32Serial()
    esp._process_data("FB,1024,2048")

    assert esp.position == [0, 0, 0]


def test_process_data_invalid_int():
    esp = ESP32Serial()
    esp._process_data("FB,abc,2048,3072")

    assert esp.position == [0, 0, 0]


def test_process_data_empty_line():
    esp = ESP32Serial()
    esp._process_data("")

    assert esp.position == [0, 0, 0]


# ============================================================
# CLOSE
# ============================================================


@patch("serial_manager.serial.Serial")
def test_close(mock_serial_class):
    esp = ESP32Serial()
    mock_serial = MagicMock()
    esp.serial = mock_serial
    esp.running = True

    esp.close()

    assert esp.serial is None
    assert esp.running is False
    mock_serial.close.assert_called_once()


@pytest.mark.parametrize("closed", [False, True])
def test_servo_waits_for_matching_confirmation(closed):
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()

    def write(payload):
        assert esp.write_lock.locked()
        assert esp.servo_state is None
        assert payload == f"SERVO,{int(closed)}\n".encode()
        esp._process_data(f"SERVO,{int(closed)}")
        return len(payload)

    esp.serial.write.side_effect = write
    assert esp.set_servo(closed, timeout=0.01) is closed
    assert esp.get_feedback()["servo"] is closed


@pytest.mark.parametrize("value", [None, 0, 1, "false", "true", [], {}])
def test_servo_rejects_non_boolean(value):
    esp = ESP32Serial()
    esp.serial = MagicMock()
    with pytest.raises(ValueError):
        esp.set_servo(value)
    esp.serial.write.assert_not_called()


@pytest.mark.parametrize(
    "line", ["SERVO,2", "SERVO,-1", "SERVO,", "SERVO,1,0", "SERVO,true", "SERVO,01"]
)
def test_servo_ignores_invalid_feedback(line):
    esp = ESP32Serial()
    esp._process_data(line)
    assert esp.servo_state is None
    assert not esp._servo_event.is_set()


def test_servo_timeout_blocks_ambiguous_retry():
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()
    esp.serial.write.side_effect = lambda payload: len(payload)
    esp._process_data("SERVO,1")
    with pytest.raises(TimeoutError):
        esp.set_servo(True, timeout=0.001)
    esp._process_data("SERVO,1")
    with pytest.raises(RuntimeError, match="Gripper not acknowledged"):
        esp.set_servo(True)
    assert esp.serial.write.call_count == 1


def test_servo_opposite_ack_does_not_confirm():
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()

    def write(payload):
        esp._process_data("SERVO,0")
        return len(payload)

    esp.serial.write.side_effect = write
    with pytest.raises(TimeoutError):
        esp.set_servo(True, timeout=0.001)
    assert esp.servo_state is False


def test_restart_cannot_confirm_a_gripper_command_from_the_previous_boot():
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()

    def write(payload):
        epoch = esp.boot_id
        esp._process_data("READY,DT2,1.0,new-boot")
        esp._process_data("SERVO,1", epoch=epoch)  # Delayed old feedback.
        esp._process_data("SERVO,0")  # New boot opens the gripper.
        return len(payload)

    esp.serial.write.side_effect = write
    with pytest.raises(ConnectionError, match="restarted"):
        esp.set_servo(True, timeout=0.01)
    assert esp.servo_state is False
    assert not esp._servo_uncertain


def test_reader_preserves_initial_gripper_state_after_ready_in_the_same_read():
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()
    esp.serial.in_waiting = 128

    def read(_size):
        esp.running = False
        return b"READY,DT2,1.0,boot\nSERVO,0\nFB2,1,10,2048,2048,2048,0,0,0,0,0\n"

    esp.serial.read.side_effect = read
    esp._read_loop()
    assert esp.servo_state is False
    assert esp.protocol == 2
    assert esp.sequence == 1


def test_servo_offline_and_run_disabled():
    esp = ESP32Serial()
    with pytest.raises(ConnectionError):
        esp.set_servo(True)
    esp.serial = MagicMock()
    esp.running = True
    with pytest.raises(RuntimeError, match="RUN"):
        esp.set_servo(True, allowed=lambda: False)
    esp.serial.write.assert_not_called()


@pytest.mark.parametrize("failure", [serial.SerialException("write failed"), 0])
def test_servo_write_failure(failure):
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()
    if isinstance(failure, Exception):
        esp.serial.write.side_effect = failure
    else:
        esp.serial.write.return_value = failure
    with pytest.raises((serial.SerialException, ConnectionError)):
        esp.set_servo(True)
    assert esp.servo_state is None


def test_servo_wait_does_not_block_stop_or_accept_concurrent_servo():
    esp = ESP32Serial()
    esp.running = True
    esp.serial = MagicMock()
    sent = threading.Event()
    results = []

    def write(payload):
        if payload.startswith(b"SERVO"):
            sent.set()
        return len(payload)

    esp.serial.write.side_effect = write
    worker = threading.Thread(target=lambda: results.append(esp.set_servo(True, timeout=1)))
    worker.start()
    try:
        assert sent.wait(0.5)
        with pytest.raises(RuntimeError, match="in progress"):
            esp.set_servo(False)
        esp.stop()
        esp.serial.write.assert_called_with(b"CMD,0,0,0\n")
        esp._process_data("SERVO,1")
    finally:
        worker.join(2)
    assert not worker.is_alive()
    assert results == [True]


def test_serial_writes_share_lock():
    esp = ESP32Serial()
    esp.serial = MagicMock()
    writes = []

    def write(payload):
        assert esp.write_lock.locked()
        assert esp.get_feedback()["servo"] is None
        writes.append(payload)
        return len(payload)

    esp.serial.write.side_effect = write
    esp.send_command(1, 2, 3)
    esp.stop()
    assert writes == [b"CMD,1,2,3\n", b"CMD,0,0,0\n"]


@patch("serial_manager.serial.Serial")
def test_close_with_exception(mock_serial_class):
    esp = ESP32Serial()
    mock_serial = MagicMock()
    mock_serial.close.side_effect = serial.SerialException("already closed")
    esp.serial = mock_serial
    esp.running = True

    esp.close()

    assert esp.serial is None
    assert esp.running is False
