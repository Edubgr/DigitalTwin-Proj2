# Headless MoveIt on the Pi

The original `moveit/moveit2:humble-release` image digest only supplies amd64.
`docker/Dockerfile.pi` instead uses the multiarchitecture ROS Humble base
(pinned digest) and installs the planning components on Ubuntu inside Docker.
The host remains Debian 13; no ROS packages are added directly to the host OS.
No RViz, VNC or ros2_control hardware execution is started. The existing HTTP
bridge and backend remain responsible for the planning/command boundary.

Build from the repository root on the Pi:

```bash
sudo env DOCKER_BUILDKIT=0 docker build -f docker/Dockerfile.pi -t digitaltwin-moveit:pi4 .
sudo install -m 0644 deploy/raspberry/digitaltwin-moveit.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now digitaltwin-moveit
sudo journalctl -u digitaltwin-moveit -n 80 --no-pager
```

The bridge is exposed only at `127.0.0.1:8081` on the Pi. Browsers use the
backend at port 8000; no direct connection to port 8081 is necessary.
The backend already uses `MOVEIT_URL=http://127.0.0.1:8081`.

## Resources and limitations

This board reports approximately 1 GB RAM. Its current kernel disables the memory
cgroup (`cgroup_disable=memory`), so Docker memory caps are not available.
The service limits CPU/PIDs, avoids GUI processes, raises the planner's OOM score,
and stops repeated restart failures after three starts within five minutes.
These measures do not guarantee memory availability or real-time deadlines.
Changing boot configuration to enable memory accounting requires a separate,
supervised change/reboot and validation; it is not done by these files.

Monitor RAM/swap, temperature and planning times under representative load before
using hardware. A successful planning smoke test is not a concurrency benchmark
or proof that all saved Paths are collision-free. The frontend and backend model
identity check must continue to pass.

Inspect `http://127.0.0.1:8000/api/moveit/health` locally on the Pi. Run
`backend/tools/check_moveit_integration.py` with the backend venv for an isolated
planning/IK/scene check (no hardware commands). The browser can then plan a
joint target and execute it in simulation, with real RUN remaining disabled.

To stop and disable planning without changing the backend:

```bash
sudo systemctl disable --now digitaltwin-moveit
```

After fixing a restart-limit failure, use `sudo systemctl reset-failed digitaltwin-moveit`
before starting again. Do not remove Docker data or unrelated containers to recover.
