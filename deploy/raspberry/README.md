# Raspberry Pi 4 — 2 GB: initial deployment

Status: initial installation verified on the user's Pi (2026-12-03).
The board reports approximately 1 GB, despite the original 2 GB inventory.
Backend, headless MuJoCo, locally served viewer assets and headless ARM64 MoveIt
were tested on the Pi, including planning/IK and browser simulation. Physical
hardware has not been connected/tested. See the progress log and `MOVEIT.md`.
Do not change the existing OS or flash the ESP32 to use these files.

## 1. Inventory first

From the project directory on the Pi, run:

```bash
python3 deploy/raspberry/preflight.py
```

This uses only the Python standard library. It reads OS/model/memory/storage,
lists stable USB device names and inspects installed package versions. It does
not open serial ports, import the simulator, start control or change networking.
Save its JSON output with the experiment records and send it for review.

The target is a 64-bit ARM Linux installation. Package versions in the existing
`requirements.txt` must be checked for this OS/Python/ARM64 combination; installing
them successfully on Windows is not evidence that they work on the Pi.

## 2. Manual backend start, after dependency validation

Create a fresh Linux `.venv`; never copy the Windows environment. Identify the
ESP32 under `/dev/serial/by-id/` and ensure the current user can access its target
device. The ESP32 may be disconnected at startup; the backend already retries.

After reviewing and installing the Python requirements:

```bash
export SERIAL_PORT=/dev/serial/by-id/ACTUAL_ESP32_DEVICE
bash deploy/raspberry/run-backend.sh
```

The script launches a single Uvicorn worker without reload. It does not enable
RUN. Start initial tests with actuator power disconnected and inspect health at
`http://PI_IP:8000/api/health`. Confirm simulation availability, serial identity,
firmware and zero applied outputs before any supervised movement tests.

Open `http://PI_IP:8000/` and `/urdf` from another device on the same trusted
network. `0.0.0.0` is a listen address, not the URL to type in the browser.
There is no new authentication layer in this deployment: do not expose port
8000 to the internet or an untrusted shared network.

## 3. Optional service template — not installed automatically

`digitaltwin.service` assumes a dedicated `digitaltwin` user/group, a readable
and writable project at `/opt/digitaltwin`, that user's access to `dialout`, and
an environment file at `/etc/digitaltwin.env`. Verify the actual OS uses that
serial group. The service must be able to write PID configuration and experiment
data; do not make the project read-only without relocating those files first.

Review `digitaltwin.env.example`, replace the serial identity, and prepare the
user, ownership and paths before installing the unit. Never run multiple backend
instances against one ESP32. Stop the manual backend before starting the service.

Only after the manual tests pass, installation can use:

```bash
sudo install -m 0644 deploy/raspberry/digitaltwin.service /etc/systemd/system/digitaltwin.service
sudo systemctl daemon-reload
sudo systemctl start digitaltwin
sudo systemctl status digitaltwin
sudo journalctl -u digitaltwin -n 100 --no-pager
```

Enable startup (`sudo systemctl enable digitaltwin`) only after a controlled
restart test. Stop it with `sudo systemctl stop digitaltwin`. Service restarts
must not automatically enable RUN or resume a Path. The existing ESP32 watchdog
remains necessary if Linux exits or stalls.

## Remaining work

- Identify the installed distribution, Python version and architecture.
- Validate dependency installation, MuJoCo and memory/CPU/thermal use on the Pi.
- MoveIt ARM64 is installed headlessly; benchmark it under representative load.
  Do not launch RViz by default on this memory-constrained board.
- Browser assets are now bundled locally; regenerate with `python3 deploy/raspberry/vendor-web.py`
  when needed (requires internet). Runtime dashboard/viewer loading was verified
  with external browser requests blocked.
- Configure a password-protected Wi-Fi AP after identifying the network manager;
  retain a recovery connection. These scripts do not change Wi-Fi or DHCP.
- Add and instrument the ultrasonic interlock and the sequential/concurrent variants.

Progress and academic methodology: `docs/sem0544-projeto-final.md`.
