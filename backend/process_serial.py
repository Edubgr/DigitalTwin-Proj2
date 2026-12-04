"""Bounded serial transport process. PID/API/parser stay in the parent process."""

import multiprocessing as mp
import queue
import threading
import time

import serial

from config import COMMAND_ACK_TIMEOUT
from serial_manager import ESP32Serial


def _shared(value, new=None, *, increment=False):
    # A killed process can abandon a semaphore. Never wait indefinitely for it.
    lock = value.get_lock()
    if not lock.acquire(timeout=0.05):
        raise serial.SerialException("Serial transport IPC synchronization timed out")
    try:
        raw = value.get_obj()
        if increment:
            raw.value += 1
        elif new is not None:
            raw.value = new
        return raw.value
    finally:
        lock.release()


def _offer_latest(channel, value, drops):
    try:
        channel.put_nowait(value)
        return
    except queue.Full:
        pass
    try:
        channel.get_nowait()
    except queue.Empty:
        pass
    _shared(drops, increment=True)
    try:
        channel.put_nowait(value)
    except queue.Full:
        pass


def serial_transport_worker(
    port, baudrate, rx, tx, replies, startup, closing, generation, authorized, drops, factory=None
):
    """Only this process opens the physical USB device. No PID or RUN at startup."""
    device = None
    seen_stop = _shared(generation)
    try:
        device = (factory or serial.Serial)(port, baudrate, timeout=0, write_timeout=0.15)
        if device.write(b"STOP\n") != 5:
            raise OSError("Incomplete startup STOP write")
        startup.put((True, None))
        parent = mp.parent_process()
        while not closing.value:
            if parent is not None and not parent.is_alive():
                break
            current = _shared(generation)
            if current != seen_stop:
                if device.write(b"STOP\n") != 5:
                    raise OSError("Incomplete priority STOP write")
                seen_stop = current
            waiting = device.in_waiting
            if waiting:
                fragment = device.read(min(waiting, 256))
                if fragment:
                    _offer_latest(rx, (time.perf_counter(), fragment), drops)
            try:
                request_id, expected, deadline, payload = tx.get_nowait()
            except queue.Empty:
                time.sleep(0.001)
                continue
            error = None
            stop = payload == b"STOP\n"
            needs_run = payload.startswith((b"CMD2,", b"CMD,", b"SERVO,"))
            if not stop and (expected != _shared(generation) or time.perf_counter() > deadline):
                error = "Serial request expired or was superseded by STOP"
            elif needs_run and _shared(authorized) != _shared(generation):
                error = "Serial transport requires a new authorized RUN"
            if error is None:
                written = device.write(payload)
                if written != len(payload):
                    raise OSError("Incomplete transport serial write")
                replies.put((request_id, written, None), timeout=0.1)
            else:
                replies.put((request_id, 0, error), timeout=0.1)
    except Exception as exc:
        try:
            startup.put_nowait((False, str(exc)))
        except queue.Full:
            pass
    finally:
        if device is not None:
            try:
                device.write(b"STOP\n")
            except (OSError, serial.SerialException):
                pass
            device.close()
        # RX is lossy/bounded; never wait for an absent parent to drain telemetry.
        rx.cancel_join_thread()


class ProcessPort:
    """Serial-compatible IPC adapter; no physical serial object exists here."""

    def __init__(self, port, baudrate, generation=0, *, _factory=None):
        context = mp.get_context("spawn")
        self._rx = context.Queue(maxsize=16)
        self._tx = context.Queue(maxsize=1)
        self._replies = context.Queue(maxsize=2)
        self._startup = context.Queue(maxsize=1)
        # A single-byte shutdown flag has no semaphore that a killed child can poison.
        self._closing = context.RawValue("b", False)
        self._generation = context.Value("q", generation)
        self._authorized = context.Value("q", -1)
        self._drops = context.Value("Q", 0)
        self._buffer = bytearray()
        self._write_lock = threading.Lock()
        self._request_id = 0
        self.last_read_at = None
        self._closed = False
        self.process = context.Process(
            target=serial_transport_worker,
            args=(
                port,
                baudrate,
                self._rx,
                self._tx,
                self._replies,
                self._startup,
                self._closing,
                self._generation,
                self._authorized,
                self._drops,
                _factory,
            ),
            name="digitaltwin-serial",
            daemon=True,
        )
        self.process.start()
        try:
            ok, error = self._startup.get(timeout=8)
            if not ok:
                raise serial.SerialException(error)
        except (queue.Empty, serial.SerialException) as exc:
            self.close()
            raise serial.SerialException("Serial transport failed to start: " + str(exc)) from exc

    @property
    def is_open(self):
        return not self._closed and self.process.is_alive()

    @property
    def in_waiting(self):
        return len(self._buffer) or 256

    def read(self, size):
        if not self.is_open:
            raise serial.SerialException("Serial transport process exited")
        if not self._buffer:
            try:
                stamp, fragment = self._rx.get(timeout=0.05)
                self.last_read_at = stamp
                self._buffer.extend(fragment)
            except queue.Empty:
                return b""
        result = bytes(self._buffer[:size])
        del self._buffer[:size]
        return result

    def priority_stop(self, generation):
        _shared(self._generation, generation)

    def authorize_run(self, generation):
        if generation != _shared(self._generation):
            raise ConnectionError("RUN was interrupted by STOP during arming")
        _shared(self._authorized, generation)

    def write(self, payload):
        return self.write_tagged(payload, _shared(self._generation))

    def write_tagged(self, payload, generation):
        with self._write_lock:
            if not self.is_open:
                raise serial.SerialException("Serial transport process exited")
            self._request_id += 1
            request_id = self._request_id
            deadline = time.perf_counter() + COMMAND_ACK_TIMEOUT
            try:
                self._tx.put((request_id, generation, deadline, payload), timeout=0.05)
                while True:
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0:
                        raise queue.Empty
                    received_id, written, error = self._replies.get(timeout=remaining)
                    if received_id != request_id:
                        continue  # Discard an ACK for a previous timed-out IPC request.
                    if error:
                        raise serial.SerialException(error)
                    return written
            except (queue.Full, queue.Empty) as exc:
                raise serial.SerialTimeoutException(
                    "Serial transport IPC deadline exceeded"
                ) from exc

    def diagnostics(self):
        try:
            drops = _shared(self._drops) if self.is_open else None
        except serial.SerialException:
            drops = None
        return {
            "worker_pid": self.process.pid,
            "worker_alive": self.is_open,
            "rx_dropped_chunks": drops,
            "last_rx_at": self.last_read_at,
        }

    def close(self):
        if self._closed and not self.process.is_alive():
            return
        self._closed = True
        self._closing.value = True
        self.process.join(timeout=1)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=1)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(timeout=1)
        if self.process.is_alive():
            raise serial.SerialException("Serial transport did not stop; refusing a second owner")
        for channel in (self._rx, self._tx, self._replies, self._startup):
            channel.cancel_join_thread()
            channel.close()


class ProcessESP32Serial(ESP32Serial):
    architecture = "concurrent"
    BOOT_WAIT_SECONDS = 0  # Start draining immediately; fresh FB2 still gates RUN.

    def _open_serial(self):
        return ProcessPort(self.port, self.baudrate, self._stop_generation)

    def _process_data(self, line, epoch=None, received_at=None):
        stamp = received_at
        if stamp is None and self.serial is not None:
            stamp = self.serial.last_read_at
        return super()._process_data(line, epoch=epoch, received_at=stamp)

    def _write_payload(self, payload, generation=None):
        return self.serial.write_tagged(
            payload, self._stop_generation if generation is None else generation
        )

    def request_stop(self):
        if self.serial is None:
            return
        with self._condition:
            self._stop_generation += 1
            try:
                self.serial.priority_stop(self._stop_generation)
            except serial.SerialException as exc:
                self.last_error = str(exc)
                self.serial._closing.value = True
            self._pending = ((), None, self._stop_generation)
            self._condition.notify()
        self._ensure_writer()

    def arm_control(self):
        generation = self._stop_generation
        super().arm_control()
        self.serial.authorize_run(generation)

    def get_feedback(self):
        result = super().get_feedback()
        result["transport"] = self.serial.diagnostics() if self.serial is not None else None
        return result
