# Wi-Fi hotspot and recovery

NetworkManager profile `digitaltwin-ap` supplies a WPA-protected 2.4 GHz network
named **DigitalTwin-Pi**, with Pi address `192.168.50.1/24`, DHCP and local DNS
via NetworkManager shared mode. The AP password is not stored in the repository.
The browser stays on the client device; no internet connection is required for
the locally served frontend assets. Some clients must explicitly choose to stay
connected to a network without internet.

The Pi's single Wi-Fi adapter cannot be assumed to keep its station connection
while providing the AP. No Ethernet cable was detected in the initial setup.

`hotspot.sh prepare` creates the AP **without activating it**, saves the station
and AP UUIDs under `/var/lib/digitaltwin/network-state.env`, and backs up existing
NetworkManager profiles in a root-only directory. Never publish that backup: it
may contain network credentials. Preparation requires an explicit password in
`DIGITALTWIN_AP_PASSWORD`, root access and `dnsmasq-base`.

## Trial

Run `hotspot.sh activate` as root, preferably through a delayed systemd task so
SSH can close cleanly. It first schedules a rollback in five minutes, then switches
Wi-Fi. Connect the client to DigitalTwin-Pi and verify:

- `http://192.168.50.1:8000/` and `/urdf`;
- dashboard/WebSocket feedback;
- `/api/moveit/health` remains healthy;
- real RUN remains off, especially while no ESP32 is connected.

Only after those checks, run `hotspot.sh confirm` as root: it stops the rollback
timer and enables the AP profile at higher autoconnect priority for future boots.
Before confirmation it will return to the previous Wi-Fi automatically. **Do not
reboot during the trial**: its recovery timer is transient and does not survive reboot.

Manual recovery: run `hotspot.sh rollback` through Ethernet or local console.
This disables AP autoconnect and activates the station UUID saved during setup.
It does not delete either network profile. Service files and the web port are
unchanged by switching networks. Keep SSH credentials separate from the AP password.

After confirmation, perform a supervised reboot test separately; a configured
autoconnect priority is not evidence that reboot recovery has been tested.
