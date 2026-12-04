"""Timestamped serial telemetry and a bounded latest-command I/O worker."""

import logging
import threading
import time
from collections import deque

import serial
from config import COMMAND_ACK_TIMEOUT, FEEDBACK_TIMEOUT

logger = logging.getLogger(__name__)


class MovingAverage:
    def __init__(self, window=3):
        if not isinstance(window, int) or window < 1:
            raise ValueError("The window must be a positive integer")
        self._buffer = deque(maxlen=window)

    def update(self, value):
        self._buffer.append(value)
        return sum(self._buffer) / len(self._buffer)

    def reset(self):
        self._buffer.clear()


class ESP32Serial:
    BOOT_WAIT_SECONDS = 2
    RECONNECT_DELAY = 2.0
    MAX_RECONNECT_ATTEMPTS = 10
    RECEIVE_IDLE_TIMEOUT = 1.0

    def __init__(self, port="COM7", baudrate=115200, filter_window=8, time_fn=None):
        self.port, self.baudrate = port, baudrate
        self.serial = None
        self.running = False
        self.position = [0, 0, 0]
        self.raw_position = [0, 0, 0]
        self.command = [0, 0, 0]
        self.applied_command = None
        self.servo_state = None
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self._filters = [MovingAverage(filter_window) for _ in range(3)]
        self._sample_times = deque(maxlen=filter_window)
        self.measurement_at = None
        self._clock = time_fn or time.perf_counter
        self._closing = threading.Event()
        self._reader_thread = None
        self._writer_thread = None
        self._condition = threading.Condition()
        self._pending = None
        self._stop_generation = 0
        self._servo_lock = threading.Lock()
        self._servo_event = threading.Event()
        self._servo_expected = None
        self._servo_uncertain = False
        self._servo_uncertain_arm_id = None
        self.received_at = None
        self.sequence = None
        self.device_time_ms = None
        self.acquired_at = None
        self._device_elapsed_ms = None
        self._device_offset = None
        self.device_status = 0
        self.protocol = 0
        self.firmware = None
        self.boot_id = 0
        self.last_error = None
        self.last_command_id = 0
        self._inflight_id = None
        self.ack_command_id = 0
        self._ack_progress_at = None
        self._arm_ack_id = None
        self._armed_samples = 0
        self.invalid_frames = 0
        self.coalesced_commands = 0
        self.proximity = None
        self.proximity_received_at = None

    def _invalidate(self):
        with self.lock:
            self.last_error = None
            self.received_at = None
            self.measurement_at = None
            self._sample_times.clear()
            self.sequence = None
            self.device_time_ms = None
            self.acquired_at = None
            self._device_elapsed_ms = None
            self._device_offset = None
            self.protocol = 0
            self.proximity = None
            self.proximity_received_at = None
            self.applied_command = None
            self.servo_state = None
            self._servo_uncertain = False
            if self._servo_expected is not None:
                self._servo_event.set()  # Wake a command that belongs to the previous boot.
            self.last_command_id = self.ack_command_id = 0
            self._ack_progress_at = None
            self._arm_ack_id = None
            self._armed_samples = 0
            self.boot_id += 1
            for moving_average in self._filters:
                moving_average.reset()
            return self.boot_id

    def connect(self):
        self._closing.clear()
        self._invalidate()
        self.serial = self._open_serial()
        if self._closing.wait(self.BOOT_WAIT_SECONDS):
            self.serial.close()
            return
        self.last_error = None
        self._servo_uncertain = False
        self.running = True
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()
        logger.info("ESP32 conectado em %s; aguardando telemetria válida", self.port)

    def _try_reconnect(self):
        self._invalidate()
        for _ in range(self.MAX_RECONNECT_ATTEMPTS):
            if self._closing.is_set():
                return False
            try:
                if self.serial is not None:
                    self.serial.close()
                self.serial = self._open_serial()
                if self._closing.wait(self.BOOT_WAIT_SECONDS):
                    self.serial.close()
                    return False
                self.last_error = None
                self._servo_uncertain = False
                self.last_command_id = self.ack_command_id = 0
                return True
            except (serial.SerialException, OSError) as exc:
                self.last_error = str(exc)
                if self._closing.wait(self.RECONNECT_DELAY):
                    return False
        return False

    def _open_serial(self):
        return serial.Serial(self.port, self.baudrate, timeout=0.05, write_timeout=0.15)

    def _write_payload(self, payload, generation=None):
        return self.serial.write(payload)

    def _read_loop(self):
        buffer = bytearray()
        last_byte_at = self._clock()
        while self.running and not self._closing.is_set():
            try:
                if self.serial is None:
                    break
                epoch = self.boot_id
                fragment = self.serial.read(min(max(self.serial.in_waiting, 1), 256))
                if fragment:
                    last_byte_at = self._clock()
                elif self._clock() - last_byte_at > self.RECEIVE_IDLE_TIMEOUT:
                    raise serial.SerialException(
                        "ESP32 telemetry stream stalled; reconnecting USB serial"
                    )
                if epoch != self.boot_id:
                    buffer.clear()
                    continue
                buffer.extend(fragment)
                while b"\n" in buffer:
                    line, _, remainder = buffer.partition(b"\n")
                    buffer = bytearray(remainder)
                    try:
                        boot_epoch = self._process_data(line.decode("ascii").strip(), epoch=epoch)
                        if boot_epoch is not None:
                            # READY and the initial SERVO state can share one serial read.
                            epoch = boot_epoch
                    except UnicodeDecodeError:
                        self.invalid_frames += 1
                if len(buffer) > 512:
                    buffer.clear()
                    self.invalid_frames += 1
            except (serial.SerialException, OSError) as exc:
                self.last_error = str(exc)
                logger.warning("Serial communication interrupted: %s", exc)
                self.running = False
                if self._try_reconnect():
                    buffer.clear()
                    last_byte_at = self._clock()
                    self.running = True
                else:
                    break

    def _process_data(self, line, epoch=None, received_at=None):
        if epoch is not None and epoch != self.boot_id:
            return
        if line.startswith(("PROX1,", "IR1,")):
            try:
                parts = line.split(",")
                infrared = parts[0] == "IR1"
                if len(parts) != 5 and not (infrared and len(parts) == 6):
                    raise ValueError("Invalid proximity frame")
                state, latched, distance, age_ms = map(int, parts[1:5])
                clear_remaining = int(parts[5]) if len(parts) == 6 else None
                if clear_remaining is not None and not 0 <= clear_remaining <= 2000:
                    raise ValueError("Invalid clearance countdown")
                if state not in (0, 1, 2) or latched not in (0, 1) or not 0 <= age_ms <= 0xFFFFFFFF:
                    raise ValueError("Invalid proximity status")
                if (infrared and distance != -1) or (
                    not infrared
                    and (
                        (state == 0 and distance != -1)
                        or (state != 0 and not 20 <= distance <= 4288)
                    )
                ):
                    raise ValueError("Invalid proximity distance")
                with self.lock:
                    if epoch is not None and epoch != self.boot_id:
                        return
                    self.proximity = {
                        "state": state,
                        "latched": bool(latched),
                        "distance_mm": None if infrared else distance,
                        "kind": "infrared" if infrared else "ultrasonic",
                        "clear_remaining_ms": clear_remaining,
                        "age_ms": age_ms,
                    }
                    self.proximity_received_at = (
                        self._clock() if received_at is None else received_at
                    )
            except ValueError:
                self.invalid_frames += 1
            return
        if line.startswith("READY"):
            with self.lock:
                if epoch is not None and epoch != self.boot_id:
                    return
                boot_epoch = self._invalidate()
                self.firmware = line
                return boot_epoch
        if line.startswith("SERVO,"):
            if line in ("SERVO,0", "SERVO,1"):
                state = line == "SERVO,1"
                with self.lock:
                    if epoch is not None and epoch != self.boot_id:
                        return
                    self.servo_state = state
                    if self._servo_expected is state:
                        self._servo_event.set()
            return
        data = line.split(",")
        modern = data[0] == "FB2"
        if not ((modern and len(data) == 11) or (data[0] == "FB" and len(data) == 4)):
            return
        try:
            numbers = [int(value) for value in data[1:]]
            if modern:
                seq, device_ms, *rest = numbers
                raw, ack, applied, status = rest[:3], rest[3], rest[4:7], rest[7]
                if (
                    not 0 <= seq <= 0xFFFFFFFF
                    or not 0 <= device_ms <= 0xFFFFFFFF
                    or not 0 <= ack <= 0xFFFFFFFF
                ):
                    raise ValueError("Invalid sequence")
                if any(abs(value) > 255 for value in applied) or status not in (0, 1, 2):
                    raise ValueError("Invalid actuator state")
            else:
                raw, seq, device_ms, ack, applied, status = numbers, None, None, 0, None, 0
            if any(value < 0 or value > 4095 for value in raw):
                raise ValueError("Invalid ADC value")
            with self.lock:
                if epoch is not None and epoch != self.boot_id:
                    return
                if modern and self.sequence is not None:
                    delta = (seq - self.sequence) & 0xFFFFFFFF
                    if not 0 < delta < 0x80000000:
                        self.invalid_frames += 1
                        return
                now = self._clock() if received_at is None else received_at
                if modern:
                    delta_ms = (
                        (device_ms - self.device_time_ms) & 0xFFFFFFFF
                        if self.device_time_ms is not None
                        else 0
                    )
                    if delta_ms >= 0x80000000:
                        self._invalidate()
                        return
                    self._device_elapsed_ms = (
                        device_ms
                        if self._device_elapsed_ms is None
                        else self._device_elapsed_ms + delta_ms
                    )
                    offset = now - self._device_elapsed_ms / 1000
                    self._device_offset = (
                        offset if self._device_offset is None else min(offset, self._device_offset)
                    )
                    self.acquired_at = min(
                        now, self._device_elapsed_ms / 1000 + self._device_offset
                    )
                else:
                    self.acquired_at = now
                self._sample_times.append(self.acquired_at)
                self.measurement_at = sum(self._sample_times) / len(self._sample_times)
                self.raw_position = raw
                self.position = [
                    int(f.update(value)) for f, value in zip(self._filters, raw, strict=True)
                ]
                self.received_at, self.sequence, self.device_time_ms = now, seq, device_ms
                self.protocol, self.device_status = (2 if modern else 1), status
                self.last_error = None
                self.applied_command = applied
                ack_in_window = (
                    self.last_command_id != 0
                    and ((self.last_command_id - ack) & 0xFFFFFFFF) < 0x80000000
                )
                ack_progressed = 0 < ((ack - self.ack_command_id) & 0xFFFFFFFF) < 0x80000000
                ack_valid = modern and (
                    ack in (self.last_command_id, self._inflight_id)
                    or ack_in_window
                    and ack_progressed
                )
                if ack_valid:
                    self._ack_progress_at = now
                if (
                    modern
                    and (ack_in_window or ack == self._inflight_id)
                    and self._arm_ack_id is not None
                    and ((ack - self._arm_ack_id) & 0xFFFFFFFF) < 0x80000000
                ):
                    self._armed_samples += 1
                else:
                    self._armed_samples = 0
                self.ack_command_id = ack
                if (
                    self._armed_samples >= self._sample_times.maxlen
                    and self._arm_ack_id != self._servo_uncertain_arm_id
                ):
                    self._servo_uncertain = False
        except (ValueError, IndexError):
            self.invalid_frames += 1

    @property
    def connected(self):
        return self.serial is not None and self.running and bool(self.serial.is_open)

    @property
    def telemetry_valid(self):
        with self.lock:
            return (
                self.connected
                and self.acquired_at is not None
                and self._clock() - self.acquired_at <= FEEDBACK_TIMEOUT
                and self.measurement_at is not None
                and self._clock() - self.measurement_at <= FEEDBACK_TIMEOUT
            )

    @property
    def ready(self):
        sensor = self.proximity_snapshot()
        return (
            self.telemetry_valid
            and self.protocol == 2
            and not self.last_error
            and (not sensor["available"] or sensor["valid"] and sensor["state"] == "clear")
        )

    @property
    def commands_healthy(self):
        return (
            self._ack_progress_at is not None
            and self._clock() - self._ack_progress_at <= COMMAND_ACK_TIMEOUT
        )

    def arm_control(self):
        if not self.ready:
            raise ConnectionError("ESP32 requires recent FB2 telemetry; update the firmware")
        sensor = self.proximity_snapshot()
        if sensor["available"]:
            # Initial RUN or controlled resume of an already active IR-paused run.
            with self.write_lock:
                if self._write_payload(b"REARM\n", self._stop_generation) != 6:
                    raise ConnectionError("ESP32 did not accept proximity rearm request")
        self._ack_progress_at = self._clock()
        self._arm_ack_id = (self.last_command_id + 1) & 0xFFFFFFFF
        self._armed_samples = 0

    def wait_armed(self, timeout=0.3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.ready:
                raise ConnectionError("Telemetry became invalid while arming")
            if self.armed_confirmed:
                return
            time.sleep(0.005)
        raise TimeoutError("ESP32 did not acknowledge motor arming")

    @property
    def armed_confirmed(self):
        sensor = self.proximity_snapshot()
        return (
            self.ready
            and self._armed_samples >= self._sample_times.maxlen
            and (not sensor["available"] or not sensor["latched"])
        )

    def send_command(self, m1, m2, m3, *, allowed=None):
        if self.serial is None:
            return False
        commands = [max(-255, min(255, int(value))) for value in (m1, m2, m3)]
        try:
            with self.write_lock:
                generation = self._stop_generation
                authorized = allowed is None or allowed()
                if not authorized:
                    commands = [0, 0, 0]
                if self.protocol == 2 and not authorized:
                    command_id = self.last_command_id
                    payload = "STOP\n"
                elif self.protocol == 2:
                    command_id = (self.last_command_id + 1) & 0xFFFFFFFF
                    payload = f"CMD2,{command_id}," + ",".join(map(str, commands)) + "\n"
                else:
                    command_id = self.last_command_id
                    payload = "CMD," + ",".join(map(str, commands)) + "\n"
                encoded = payload.encode("ascii")
                self._inflight_id = command_id
                if self._write_payload(encoded, generation) != len(encoded):
                    raise ConnectionError("Incomplete serial write")
                with self.lock:
                    if self.last_command_id == 0:
                        self._ack_progress_at = self._clock()
                    self.last_command_id = command_id
                    self.command = commands
            return True
        except (serial.SerialException, OSError) as exc:
            self.last_error = str(exc)
            logger.error("Falha ao enviar comando: %s", exc)
            raise ConnectionError(str(exc)) from exc
        finally:
            self._inflight_id = None

    def _ensure_writer(self):
        with self._condition:
            if self._writer_thread is None or not self._writer_thread.is_alive():
                self._writer_thread = threading.Thread(target=self._write_loop, daemon=True)
                self._writer_thread.start()

    def request_command(self, *values, allowed=None):
        self._ensure_writer()
        with self._condition:
            if self._pending is not None:
                self.coalesced_commands += 1
            self._pending = (values, allowed, self._stop_generation)
            self._condition.notify()

    def request_stop(self):
        if self.serial is None:
            return
        self._ensure_writer()
        with self._condition:
            self._stop_generation += 1
            self._pending = ((), None, self._stop_generation)
            self._condition.notify()

    def _write_loop(self):
        while not self._closing.is_set():
            with self._condition:
                self._condition.wait_for(
                    lambda: self._pending is not None or self._closing.is_set()
                )
                if self._closing.is_set():
                    return
                values, allowed, generation = self._pending
                self._pending = None
            try:
                if not values:
                    self.stop()
                    continue
                self.send_command(
                    *values,
                    allowed=lambda generation=generation, allowed=allowed: (
                        generation == self._stop_generation and (allowed is None or allowed())
                    ),
                )
            except ConnectionError:
                continue

    def set_servo(self, closed, timeout=1.5, allowed=None):
        if type(closed) is not bool:
            raise ValueError("closed must be a boolean")
        if not self._servo_lock.acquire(blocking=False):
            raise RuntimeError("Gripper command already in progress")
        try:
            with self.write_lock:
                generation = self._stop_generation
                if allowed is not None and not allowed():
                    raise RuntimeError("RUN is not active")
                if not self.connected:
                    raise ConnectionError("ESP32 disconnected")
                if self._servo_uncertain:
                    raise RuntimeError("Gripper not acknowledged. Restart RUN.")
                with self.lock:
                    boot_id = self.boot_id
                    arm_id = self._arm_ack_id
                    self._servo_expected = closed
                    self._servo_event.clear()
                try:
                    payload = f"SERVO,{int(closed)}\n".encode("ascii")
                    if self._write_payload(payload, generation) != len(payload):
                        raise ConnectionError("Incomplete serial write")
                except Exception:
                    self._servo_uncertain = True
                    self._servo_uncertain_arm_id = arm_id
                    raise
            confirmed = self._servo_event.wait(timeout)
            with self.lock:
                if self.boot_id != boot_id:
                    raise ConnectionError("ESP32 restarted during gripper command")
                if not confirmed:
                    self._servo_uncertain = True
                    self._servo_uncertain_arm_id = arm_id
                    raise TimeoutError("ESP32 SERVO acknowledgement timed out")
            if allowed is not None and not allowed():
                raise RuntimeError("RUN interrupted")
            return closed
        finally:
            with self.lock:
                self._servo_expected = None
            self._servo_lock.release()

    def get_feedback(self):
        with self.lock:
            now = self._clock()
            return {
                "position": self.position.copy(),
                "raw_position": self.raw_position.copy(),
                "command": self.command.copy(),
                "servo": self.servo_state,
                "applied_command": self.applied_command.copy()
                if self.applied_command is not None
                else [None] * 3,
                "valid": self.telemetry_valid,
                "ready": self.ready,
                "received_at": self.received_at,
                "acquired_at": self.acquired_at,
                "measurement_at": self.measurement_at,
                "age": now - self.acquired_at if self.acquired_at is not None else None,
                "time_quality": "device_clock_estimated" if self.protocol == 2 else "receive_only",
                "sequence": self.sequence,
                "device_time_ms": self.device_time_ms,
                "protocol": self.protocol,
                "boot_id": self.boot_id,
                "firmware": self.firmware,
                "last_command_id": self.last_command_id,
                "ack_command_id": self.ack_command_id,
                "error": self.last_error,
                "device_status": self.device_status,
                "invalid_frames": self.invalid_frames,
                "coalesced_commands": self.coalesced_commands,
                "proximity": self.proximity_snapshot(now),
            }

    def proximity_snapshot(self, now=None):
        with self.lock:
            if self.proximity is None or self.proximity_received_at is None:
                return {
                    "available": False,
                    "valid": False,
                    "state": "unavailable",
                    "distance_mm": None,
                    "latched": None,
                }
            elapsed = max(0, (self._clock() if now is None else now) - self.proximity_received_at)
            age_ms = self.proximity["age_ms"] + elapsed * 1000
            fresh = self.connected and elapsed <= FEEDBACK_TIMEOUT and age_ms <= 150
            state = ("unknown", "clear", "blocked")[self.proximity["state"]] if fresh else "stale"
            valid = fresh and state != "unknown"
            return {
                "available": True,
                "valid": valid,
                "state": state,
                "distance_mm": self.proximity["distance_mm"] if valid else None,
                "latched": self.proximity["latched"],
                "age_ms": age_ms,
                "kind": self.proximity.get("kind", "ultrasonic"),
                "clear_remaining_ms": self.proximity.get("clear_remaining_ms") if fresh else None,
            }

    def stop(self):
        if self.protocol == 2 and self.serial is not None:
            try:
                with self.write_lock:
                    if self.serial.write(b"STOP\n") != 5:
                        raise ConnectionError("Incomplete serial STOP write")
                    self.command = [0, 0, 0]
                return True
            except (serial.SerialException, OSError) as exc:
                self.last_error = str(exc)
                raise ConnectionError(str(exc)) from exc
        return self.send_command(0, 0, 0)

    def close(self):
        self._closing.set()
        self.running = False
        with self._condition:
            self._condition.notify_all()
        try:
            self.stop()
        except ConnectionError:
            logger.exception("Falha ao parar durante fechamento")
        for thread in (self._reader_thread, self._writer_thread):
            if thread is not None:
                thread.join(timeout=1)
        if self.serial is not None:
            try:
                self.serial.close()
            except serial.SerialException:
                logger.exception("Falha ao fechar serial")
        self.serial = None
