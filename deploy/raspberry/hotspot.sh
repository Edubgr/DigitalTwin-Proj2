#!/usr/bin/env bash
# NetworkManager hotspot trial with timed recovery. Run as root.
set -euo pipefail
STATE=/var/lib/digitaltwin/network-state.env
PROFILE=digitaltwin-ap
SELF="$(readlink -f "$0")"
[[ "$EUID" == 0 ]] || { echo 'Run as root.' >&2; exit 1; }

case "${1:-}" in
prepare)
    [[ ! -e "$STATE" ]] || { echo 'Network state already exists; refusing to overwrite.' >&2; exit 1; }
    : "${DIGITALTWIN_AP_PASSWORD:?Set a hotspot password before preparation}"
    [[ ${#DIGITALTWIN_AP_PASSWORD} -ge 12 && ${#DIGITALTWIN_AP_PASSWORD} -le 63 ]] || exit 1
    [[ "$(nmcli -g WIFI-PROPERTIES.AP device show wlan0)" == yes ]] || exit 1
    command -v dnsmasq >/dev/null
    STA_UUID="$(nmcli -g GENERAL.CON-UUID device show wlan0)"
    [[ "$STA_UUID" =~ ^[a-fA-F0-9-]{36}$ ]] || exit 1
    AP_UUID="$(cat /proc/sys/kernel/random/uuid)"
    install -d -m 700 /var/lib/digitaltwin
    cp -a /etc/NetworkManager/system-connections /var/lib/digitaltwin/connections-backup
    nmcli connection add type wifi ifname wlan0 con-name "$PROFILE" ssid DigitalTwin-Pi connection.uuid "$AP_UUID"
    nmcli connection modify uuid "$AP_UUID" connection.autoconnect no \
        802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 \
        802-11-wireless.powersave 2 wifi-sec.key-mgmt wpa-psk \
        wifi-sec.psk "$DIGITALTWIN_AP_PASSWORD" ipv4.method shared \
        ipv4.addresses 192.168.50.1/24 ipv4.never-default yes ipv6.method disabled
    umask 077
    printf 'STA_UUID=%s\nAP_UUID=%s\n' "$STA_UUID" "$AP_UUID" > "$STATE"
    echo 'Hotspot prepared, not activated. Password is stored only in the NetworkManager profile.'
    ;;
activate)
    source "$STATE"
    systemd-run --unit=digitaltwin-wifi-rollback --on-active=5m /bin/bash "$SELF" rollback
    nmcli --wait 30 connection up uuid "$AP_UUID"
    ;;
confirm)
    source "$STATE"
    [[ "$(nmcli -g GENERAL.CON-UUID device show wlan0)" == "$AP_UUID" ]] || { echo 'Hotspot is not active; refusing confirmation.' >&2; exit 1; }
    nmcli connection modify uuid "$AP_UUID" connection.autoconnect yes connection.autoconnect-priority 100
    systemctl stop digitaltwin-wifi-rollback.timer
    echo 'Hotspot confirmed and enabled for future boots.'
    ;;
rollback)
    source "$STATE"
    nmcli connection modify uuid "$AP_UUID" connection.autoconnect no
    nmcli --wait 45 connection up uuid "$STA_UUID"
    echo 'Previous Wi-Fi connection restored.'
    ;;
*) echo 'Usage: hotspot.sh prepare|activate|confirm|rollback' >&2; exit 1 ;;
esac
