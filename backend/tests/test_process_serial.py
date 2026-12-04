import asyncio
import multiprocessing as mp
import os
import queue
import time

import pytest
import serial

from control import RobotControl
from process_serial import ProcessESP32Serial, ProcessPort


class FakeFactory:
    def __init__(self, log, presence, remaining):
        self.log, self.presence, self.remaining = log, presence, remaining

    def __call__(self, *args, **kwargs):
        return FakeDevice(self.log, self.presence, self.remaining)


class BrokenFactory:
    def __call__(self, *args, **kwargs):
        raise serial.SerialException("test port unavailable")


class FakeDevice:
    def __init__(self, log, presence, remaining):
        self.log, self.presence, self.remaining = log, presence, remaining
        self.buffer = bytearray(b"READY,DT2,1.2,fake-process\n")
        self.sequence = self.ack = 0
        self.applied = [0, 0, 0]
        self.latched = True
        self.next_sample = 0
        self.log.put((os.getpid(), "open"))

    @property
    def in_waiting(self):
        if not self.buffer and time.perf_counter() >= self.next_sample:
            self.next_sample = time.perf_counter() + 0.01
            self.sequence += 1
            blocked = bool(self.presence.value)
            if blocked:
                self.latched = True
                self.applied = [0, 0, 0]
            fb = f"FB2,{self.sequence},{self.sequence * 10},2048,2048,2048,{self.ack},{','.join(map(str, self.applied))},0\n"
            ir = f"IR1,{2 if blocked else 1},{int(self.latched)},-1,0,{self.remaining.value}\n"
            self.buffer.extend((fb + ir).encode())
        return len(self.buffer)

    def read(self, size):
        result = bytes(self.buffer[:size])
        del self.buffer[:size]
        return result

    def write(self, payload):
        self.log.put((os.getpid(), payload))
        fields = payload.decode().strip().split(",")
        if fields[0] == "STOP":
            self.applied = [0, 0, 0]
        elif fields[0] == "REARM" and not self.presence.value:
            self.latched = False
        elif fields[0] == "CMD2" and not self.latched and not self.presence.value:
            self.ack = int(fields[1])
            self.applied = list(map(int, fields[2:]))
        elif fields[0] == "SERVO" and not self.latched and not self.presence.value:
            self.buffer.extend(payload)
        return len(payload)

    def close(self):
        self.log.put((os.getpid(), "close"))


def fixture():
    context = mp.get_context("spawn")
    log = context.Queue()
    presence, remaining = context.Value("b", False), context.Value("i", 0)
    return log, presence, remaining, FakeFactory(log, presence, remaining)


def drain(log):
    rows = []
    while True:
        try:
            rows.append(log.get(timeout=0.03))
        except queue.Empty:
            return rows


def test_real_spawn_process_exclusively_owns_port_and_stop_invalidates_old_work():
    log, presence, remaining, factory = fixture()
    port = ProcessPort("fake", 115200, _factory=factory)
    try:
        assert port.process.pid != os.getpid()
        assert port.read(256)
        assert port.last_read_at <= time.perf_counter()
        with pytest.raises(serial.SerialException, match="authorized RUN"):
            port.write(b"CMD2,1,80,80,80\n")
        port.authorize_run(0)
        port.write(b"REARM\n")
        port.write(b"CMD2,1,80,80,80\n")
        port.priority_stop(1)
        with pytest.raises(serial.SerialException, match="superseded"):
            port.write_tagged(b"CMD2,2,90,90,90\n", 0)
        with pytest.raises(ConnectionError):
            port.authorize_run(0)
        with pytest.raises(serial.SerialException, match="authorized RUN"):
            port.write_tagged(b"CMD2,2,90,90,90\n", 1)
    finally:
        pid = port.process.pid
        port.close()
    rows = drain(log)
    assert all(owner == pid for owner, _ in rows)
    assert any(payload == b"STOP\n" for _, payload in rows)
    assert not any(payload == b"CMD2,2,90,90,90\n" for _, payload in rows)
    assert not port.process.is_alive()


def test_worker_death_invalidates_transport_and_startup_failure_is_reported():
    log, presence, remaining, factory = fixture()
    port = ProcessPort("fake", 115200, _factory=factory)
    port.process.terminate()
    port.process.join(timeout=3)
    try:
        assert not port.is_open
        with pytest.raises(serial.SerialException):
            port.read(256)
    finally:
        port.close()
    with pytest.raises(serial.SerialException, match="unavailable"):
        ProcessPort("fake", 115200, _factory=BrokenFactory())


def test_expired_ipc_request_never_reaches_the_device():
    log, presence, remaining, factory = fixture()
    port = ProcessPort("fake", 115200, _factory=factory)
    try:
        port.authorize_run(0)
        port._tx.put((100, 0, time.perf_counter() - 1, b"SERVO,1\n"))
        _, written, error = port._replies.get(timeout=2)
        assert written == 0 and "expired" in error
    finally:
        port.close()
    assert not any(payload == b"SERVO,1\n" for _, payload in drain(log))


def test_receive_queue_is_bounded_and_reports_drops_without_blocking_stop():
    log, presence, remaining, factory = fixture()
    port = ProcessPort("fake", 115200, _factory=factory)
    try:
        # Keep the parent idle so 100 Hz telemetry exceeds the 16-chunk queue.
        time.sleep(0.3)
        assert port.diagnostics()["rx_dropped_chunks"] > 0
        assert port.write(b"STOP\n") == 5
        assert port.is_open
    finally:
        port.close()


def test_concurrent_parser_uses_worker_timestamp_so_ipc_delay_cannot_make_old_data_fresh():
    esp = ProcessESP32Serial(time_fn=lambda: 10.0)

    class Transport:
        is_open = True
        last_read_at = 9.0

    esp.serial = Transport()
    esp.running = True
    esp._process_data("FB2,1,100,2048,2048,2048,0,0,0,0,0")
    esp._process_data("IR1,1,1,-1,0,0")
    assert not esp.telemetry_valid and not esp.ready
    assert esp.proximity_snapshot()["state"] == "stale"


def test_sil_same_control_arming_presence_resume_gripper_and_stop_over_process_ipc():
    async def scenario():
        log, presence, remaining, factory = fixture()

        class Transport(ProcessESP32Serial):
            def _open_serial(self):
                return ProcessPort("fake", 115200, self._stop_generation, _factory=factory)

        esp = Transport(filter_window=3)
        control = RobotControl(esp)
        await asyncio.to_thread(esp.connect)
        task = asyncio.create_task(control.run())
        try:
            deadline = time.monotonic() + 3
            while not esp.ready and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            assert esp.ready
            control.enable()
            await asyncio.sleep(0.18)
            assert control.control_enabled and not control.arming
            assert control.architecture == "concurrent"
            assert await asyncio.to_thread(
                esp.set_servo, True, allowed=lambda: control.control_enabled
            )
            presence.value = True
            remaining.value = 2000
            await asyncio.sleep(0.09)
            assert control.proximity_paused
            presence.value = False
            remaining.value = 0
            await asyncio.sleep(0.2)
            assert control.control_enabled and not control.proximity_paused
            control.stop_motors("Manual STOP")
            await asyncio.sleep(0.04)
            assert not control.control_enabled
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            worker = esp.serial.process
            await asyncio.to_thread(esp.close)
            assert not worker.is_alive()

    asyncio.run(scenario())
