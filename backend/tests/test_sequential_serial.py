import asyncio
import threading
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import serial

from control import RobotControl
from sequential_serial import SequentialESP32Serial


class Port:
    def __init__(self):
        self.is_open = True
        self.buffer = bytearray()
        self.writes = []
        self.io_threads = []
        self.sequence = 0
        self.ack = 0
        self.applied = [0, 0, 0]
        self.blocked = False
        self.latched = True
        self.remaining = 0
        self.emit_enabled = True

    @property
    def in_waiting(self):
        self.io_threads.append(threading.get_ident())
        if not self.buffer and self.emit_enabled:
            self.sequence += 1
            state = 2 if self.blocked else 1
            if self.blocked:
                self.applied = [0, 0, 0]
                self.latched = True
            fb = f"FB2,{self.sequence},{self.sequence * 10},2048,2048,2048,{self.ack},{','.join(map(str, self.applied))},0\n"
            ir = f"IR1,{state},{int(self.latched)},-1,0,{self.remaining}\n"
            self.buffer.extend((fb + ir).encode())
        return len(self.buffer)

    def read(self, count):
        self.io_threads.append(threading.get_ident())
        result = bytes(self.buffer[:count])
        del self.buffer[:count]
        return result

    def write(self, payload):
        self.io_threads.append(threading.get_ident())
        self.writes.append(payload)
        fields = payload.decode().strip().split(",")
        if fields[0] == "STOP":
            self.applied = [0, 0, 0]
        elif fields[0] == "REARM" and not self.blocked:
            self.latched = False
        elif fields[0] == "CMD2" and not self.blocked and not self.latched:
            self.ack = int(fields[1])
            self.applied = list(map(int, fields[2:]))
        elif fields[0] == "SERVO" and not self.blocked and not self.latched:
            self.buffer.extend(payload)
        return len(payload)

    def close(self):
        self.io_threads.append(threading.get_ident())
        self.is_open = False


def connected():
    port = Port()
    esp = SequentialESP32Serial(filter_window=3)
    with patch("sequential_serial.serial.Serial", return_value=port) as factory:
        esp.poll_input()
        assert factory.call_args.kwargs == {"timeout": 0, "write_timeout": 0.15}
    return esp, port


def test_no_reader_writer_threads_and_requests_do_not_write_the_port():
    esp, port = connected()
    assert esp.telemetry_valid and esp.ready
    esp.arm_control()
    esp.request_command(0, 0, 0)
    assert port.writes == []
    esp.flush_output()
    assert port.writes == [b"STOP\n", b"REARM\n", b"CMD2,1,0,0,0\n"]
    assert esp._reader_thread is None and esp._writer_thread is None
    assert set(port.io_threads) == {threading.get_ident()}


def test_stop_invalidates_previous_commands_and_has_priority():
    esp, port = connected()
    esp.arm_control()
    esp.request_command(90, 90, 90)
    esp.request_stop()
    esp.request_command(0, 0, 0)
    esp.flush_output()
    assert b"REARM\n" not in port.writes
    assert port.writes[0] == b"STOP\n"
    assert all(b"90" not in payload for payload in port.writes)


def test_serial_owner_cannot_be_changed_by_a_web_worker():
    esp, port = connected()
    errors = []

    def attempt():
        try:
            esp.poll_input()
        except RuntimeError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=attempt)
    thread.start()
    thread.join()
    assert errors and "owner" in errors[0]


def test_bounded_receive_and_ready_discards_preboot_intents():
    esp, port = connected()
    esp.request_command(80, 80, 80)
    port.buffer.extend(b"READY,DT2,1.2,test\nSERVO,0\n")
    esp.poll_input()
    esp.flush_output()
    assert port.writes == [b"STOP\n"]
    assert esp.servo_state is False
    port.buffer.extend(b"x" * 5000)
    esp.poll_input()
    assert len(esp._rx) <= esp.MAX_RX_BYTES


def test_write_failure_invalidates_measurement_and_drops_motion():
    esp, port = connected()
    esp.request_command(80, 80, 80)
    port.write = lambda payload: 0
    esp.flush_output()
    assert not esp.connected and not esp.telemetry_valid
    assert esp._pending is None
    assert "Incomplete" in esp.last_error


def test_reconnect_delay_does_not_sleep_in_control_cycle():
    now = [0.0]
    esp = SequentialESP32Serial(time_fn=lambda: now[0])
    with patch(
        "sequential_serial.serial.Serial", side_effect=serial.SerialException("offline")
    ) as factory:
        esp.poll_input()
        esp.poll_input()
        assert factory.call_count == 1
        now[0] = 2.0
        esp.poll_input()
        assert factory.call_count == 2


def test_sil_arming_presence_pause_resume_stop_and_gripper_share_one_io_owner():
    async def scenario():
        esp, port = connected()
        control = RobotControl(esp)
        control.enable()
        task = asyncio.create_task(control.run())
        try:
            await asyncio.sleep(0.08)
            assert not control.arming and control.control_enabled
            assert control.architecture == "sequential"
            assert control.timing.snapshot()["architecture"] == "sequential"
            closed = await asyncio.to_thread(
                esp.set_servo, True, allowed=lambda: control.control_enabled
            )
            assert closed is True and b"SERVO,1\n" in port.writes
            control.targets[:] = [110] * 3
            await asyncio.sleep(0.025)
            port.blocked = True
            port.remaining = 2000
            await asyncio.sleep(0.03)
            assert control.proximity_paused and port.applied == [0, 0, 0]
            port.remaining = 1
            await asyncio.sleep(0.025)
            assert control.proximity_paused
            port.blocked = False
            port.remaining = 0  # Firmware qualification is tested separately in C++.
            await asyncio.sleep(0.09)
            assert control.control_enabled and not control.proximity_paused
            assert control.targets == [110] * 3
            control.stop_motors("Manual STOP")
            await asyncio.sleep(0.025)
            assert not control.control_enabled and port.applied == [0, 0, 0]
            assert set(port.io_threads) == {threading.get_ident()}
            assert esp._reader_thread is None and esp._writer_thread is None
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            esp.close()

    asyncio.run(scenario())


def test_gripper_timeout_before_submission_cannot_leak_into_later_cycles():
    async def scenario():
        esp, port = connected()
        with pytest.raises(TimeoutError):
            await asyncio.to_thread(esp.set_servo, True, timeout=0.01)
        assert esp._servo_pending is None and not esp._servo_uncertain
        esp.flush_output()
        assert not any(payload.startswith(b"SERVO") for payload in port.writes)
        esp.close()

    asyncio.run(scenario())


def test_expired_gripper_ticket_cannot_wake_a_later_request():
    esp, port = connected()
    old = {"expired": True}
    esp._servo_pending = old
    esp._servo_active = {"expired": False}
    esp._servo_event.clear()
    esp.flush_output()
    assert not esp._servo_event.is_set() and esp._servo_error is None
    assert not any(payload.startswith(b"SERVO") for payload in port.writes)


@pytest.mark.parametrize("architecture", ["sequential", "current_asyncio_backend", "concurrent"])
def test_startup_selects_architecture_without_connecting_or_starting_run(architecture):
    env = {**os.environ, "HOST_ARCHITECTURE": architecture}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; assert main.control.architecture == '"
            + architecture
            + "'; assert not main.control.control_enabled; assert main.esp32.serial is None; print(main.control.architecture)",
        ],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_invalid_architecture_fails_startup_instead_of_silently_changing_mode():
    env = {**os.environ, "HOST_ARCHITECTURE": "invalid"}
    result = subprocess.run(
        [sys.executable, "-c", "import config"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0 and "HOST_ARCHITECTURE" in result.stderr
