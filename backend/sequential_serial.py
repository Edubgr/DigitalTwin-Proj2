"""Sequential reference: acquisition and bounded output run only in the host cycle.

HTTP handlers enqueue intents; no reader/writer/reconnect threads own this port.
The parser, filters, ACK tracking and command format are shared with ESP32Serial.
"""

import threading

import serial

from serial_manager import ESP32Serial


class SequentialESP32Serial(ESP32Serial):
    sequential_io = True
    MAX_RX_BYTES = 2048
    MAX_RX_LINES = 64
    WRITE_TIMEOUT = 0.15  # Same bound as the existing threaded serial implementation.

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._rx = bytearray()
        self._next_connect_at = 0
        self._last_byte_at = None
        self._opened_at = None
        self._stop_pending = False
        self._rearm_pending = None
        self._servo_pending = None
        self._servo_active = None
        self._servo_error = None
        self._owner_thread = None

    def _claim_owner(self):
        owner = threading.get_ident()
        if self._owner_thread is None:
            self._owner_thread = owner
        elif owner != self._owner_thread:
            raise RuntimeError("Sequential serial I/O must run in the control-loop owner")

    def _discard_intents(self):
        with self._condition:
            self._stop_generation += 1
            self._pending = self._rearm_pending = None
            if self._servo_pending is not None:
                self._servo_error = "Serial session changed before gripper submission"
                self._servo_pending = None
                self._servo_event.set()

    def connect(self):
        self._claim_owner()
        self._closing.clear()
        self._discard_intents()
        self._invalidate()
        self._rx.clear()
        self.serial = serial.Serial(
            self.port, self.baudrate, timeout=0, write_timeout=self.WRITE_TIMEOUT
        )
        self.running = True
        self._opened_at = self._last_byte_at = self._clock()
        self.last_error = None
        # Give the ESP32 time to boot without blocking or sleeping in the cycle.
        self._stop_pending = True

    def _io_failed(self, exc):
        self.running = False
        if self.serial is not None:
            try:
                self.serial.close()
            except (serial.SerialException, OSError):
                pass
        self.serial = None
        self._discard_intents()
        self._invalidate()
        self.last_error = str(exc)
        self._rx.clear()
        self._stop_pending = True
        self._next_connect_at = self._clock() + self.RECONNECT_DELAY

    def poll_input(self):
        """Bounded nonblocking acquisition; connection attempts belong to this cycle."""
        self._claim_owner()
        if self._closing.is_set():
            return
        try:
            if not self.connected:
                if self._clock() < self._next_connect_at:
                    return
                self.connect()
            waiting = self.serial.in_waiting
            fragment = self.serial.read(min(waiting, self.MAX_RX_BYTES)) if waiting else b""
            if fragment:
                self._last_byte_at = self._clock()
            elif (
                self._clock() - self._opened_at > 2
                and self._clock() - self._last_byte_at > self.RECEIVE_IDLE_TIMEOUT
            ):
                raise serial.SerialException(
                    "ESP32 telemetry stream stalled; reconnecting USB serial"
                )
            self._rx.extend(fragment)
            epoch = self.boot_id
            for _ in range(self.MAX_RX_LINES):
                if b"\n" not in self._rx:
                    break
                line, _, remainder = self._rx.partition(b"\n")
                self._rx = bytearray(remainder)
                try:
                    boot_epoch = self._process_data(line.decode("ascii").strip(), epoch=epoch)
                    if boot_epoch is not None:
                        self._discard_intents()
                        self._stop_pending = True
                        epoch = boot_epoch
                except UnicodeDecodeError:
                    self.invalid_frames += 1
            if len(self._rx) > 4096:
                raise serial.SerialException(
                    "Sequential receive buffer exceeded its bounded capacity"
                )
        except (serial.SerialException, OSError) as exc:
            self._io_failed(exc)

    def request_command(self, *values, allowed=None):
        with self._condition:
            if self._pending is not None:
                self.coalesced_commands += 1
            self._pending = (values, allowed, self._stop_generation)

    def request_stop(self):
        with self._condition:
            self._stop_generation += 1
            self._pending = self._rearm_pending = None
            self._stop_pending = True
            if self._servo_pending is not None:
                self._servo_error = "STOP cancelled the pending gripper command"
                self._servo_pending = None
                self._servo_event.set()

    def arm_control(self):
        if not self.ready:
            raise ConnectionError("ESP32 requires recent clear telemetry before arming")
        with self._condition:
            self._rearm_pending = (self._stop_generation, self.boot_id)
            self._ack_progress_at = self._clock()
            self._arm_ack_id = (self.last_command_id + 1) & 0xFFFFFFFF
            self._armed_samples = 0

    def _write_exact(self, payload):
        if self.serial.write(payload) != len(payload):
            raise ConnectionError("Incomplete sequential serial write")

    def flush_output(self):
        """STOP precedes rearm, latest PWM and at most one gripper submission."""
        self._claim_owner()
        if not self.connected:
            return
        try:
            with self._condition:
                stop = self._stop_pending
                self._stop_pending = False
                rearm, self._rearm_pending = self._rearm_pending, None
                command, self._pending = self._pending, None
                grip, self._servo_pending = self._servo_pending, None
            if stop:
                self._write_exact(b"STOP\n")
                self.command = [0, 0, 0]
            if rearm is not None:
                generation, boot = rearm
                if generation == self._stop_generation and boot == self.boot_id and self.ready:
                    if self.proximity_snapshot()["available"]:
                        self._write_exact(b"REARM\n")
            if command is not None:
                values, allowed, generation = command
                super().send_command(
                    *values,
                    allowed=lambda: (
                        generation == self._stop_generation and (allowed is None or allowed())
                    ),
                )
            if grip is not None:
                with self._condition:
                    if grip is not self._servo_active or grip["expired"]:
                        pass  # A timed-out ticket cannot wake or affect a later request.
                    elif (
                        grip["generation"] != self._stop_generation
                        or grip["boot"] != self.boot_id
                        or grip["expired"]
                        or not self.armed_confirmed
                        or (grip["allowed"] is not None and not grip["allowed"]())
                    ):
                        self._servo_error = "RUN interrupted before gripper submission"
                        self._servo_event.set()
                    else:
                        grip["submitted"] = True
                        self._servo_expected = grip["closed"]
                        self._write_exact(f"SERVO,{int(grip['closed'])}\n".encode("ascii"))
        except (serial.SerialException, OSError, ConnectionError) as exc:
            self._io_failed(exc)

    def set_servo(self, closed, timeout=1.5, allowed=None):
        """The caller can wait on a worker; only flush_output writes the port."""
        if type(closed) is not bool:
            raise ValueError("closed must be a boolean")
        if not self._servo_lock.acquire(blocking=False):
            raise RuntimeError("Gripper command already in progress")
        grip = None
        try:
            with self._condition:
                if not self.connected or (allowed is not None and not allowed()):
                    raise ConnectionError("RUN or ESP32 unavailable")
                if self._servo_uncertain:
                    raise RuntimeError("Gripper not acknowledged. Restart RUN.")
                self._servo_error = None
                self._servo_expected = None  # Only a submitted command may receive an ACK.
                self._servo_event.clear()
                grip = {
                    "closed": closed,
                    "allowed": allowed,
                    "generation": self._stop_generation,
                    "boot": self.boot_id,
                    "submitted": False,
                    "expired": False,
                }
                self._servo_pending = grip
                self._servo_active = grip
            confirmed = self._servo_event.wait(timeout)
            with self._condition:
                grip["expired"] = True
                if self._servo_pending is grip:
                    self._servo_pending = None
                if self.boot_id != grip["boot"]:
                    raise ConnectionError("ESP32 restarted during gripper command")
                if self._servo_error:
                    raise RuntimeError(self._servo_error)
                if not confirmed:
                    if grip["submitted"]:
                        self._servo_uncertain = True
                        self._servo_uncertain_arm_id = self._arm_ack_id
                    raise TimeoutError("ESP32 SERVO acknowledgement timed out")
            if allowed is not None and not allowed():
                raise RuntimeError("RUN interrupted")
            return closed
        finally:
            with self._condition:
                if self._servo_active is grip:
                    self._servo_active = None
                    self._servo_expected = None
            self._servo_lock.release()

    def close(self):
        self._claim_owner()
        self._closing.set()
        self.request_stop()
        self.flush_output()
        self.running = False
        if self.serial is not None:
            self.serial.close()
        self.serial = None
