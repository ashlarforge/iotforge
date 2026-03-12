#!/usr/bin/env python3
"""
ELK-BLEDDM ceiling light controller via BLE GATT.

Controls ceiling lights with Bluetrum Technology chips using the ELK-BLEDOM protocol.
Service 0xFFF0, write to char 0xFFF3 (write-without-response), notify on char 0xFFF4.

Usage:
    python3 elk_ble_ctl.py off                    # turn off
    python3 elk_ble_ctl.py on                     # turn on
    python3 elk_ble_ctl.py brightness 50          # set brightness (0-100)
    python3 elk_ble_ctl.py color 255 0 0          # set RGB color
    python3 elk_ble_ctl.py white 50               # white mode with brightness
    python3 elk_ble_ctl.py read                   # read current FFF3 value
    python3 elk_ble_ctl.py scan                   # scan for ELK-BLE devices
    python3 elk_ble_ctl.py --mac XX:XX:XX:XX:XX:XX on  # specify MAC
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import bleak

# ── Constants ────────────────────────────────────────────────
DEFAULT_MAC = "BE:27:8B:00:39:34"
SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
CHAR_WRITE_UUID = "0000fff3-0000-1000-8000-00805f9b34fb"
CHAR_NOTIFY_UUID = "0000fff4-0000-1000-8000-00805f9b34fb"


# ── ELK-BLEDOM Protocol ─────────────────────────────────────
# Commands are 9 bytes: [0x7E, cmd_type, cmd, arg1, arg2, arg3, arg4, 0x00, 0xEF]


def cmd_on() -> bytes:
    """Power ON."""
    return bytes([0x7E, 0x00, 0x04, 0x01, 0x00, 0x00, 0x00, 0x00, 0xEF])


def cmd_off() -> bytes:
    """Power OFF."""
    return bytes([0x7E, 0x00, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0xEF])


def cmd_brightness(level: int) -> bytes:
    """Set brightness 0-100 (0x00-0x64)."""
    level = max(0, min(100, level))
    return bytes([0x7E, 0x00, 0x01, level, 0x00, 0x00, 0x00, 0x00, 0xEF])


def cmd_color(r: int, g: int, b: int) -> bytes:
    """Set RGB color."""
    return bytes([0x7E, 0x00, 0x05, 0x03, r & 0xFF, g & 0xFF, b & 0xFF, 0x00, 0xEF])


def cmd_white(brightness: int) -> bytes:
    """White mode with brightness 0-100."""
    brightness = max(0, min(100, brightness))
    return bytes([0x7E, 0x00, 0x05, 0x86, brightness, brightness, 0x00, 0x00, 0xEF])


# ── BLE Operations ───────────────────────────────────────────


async def scan_elk_devices(duration: float = 5.0) -> list[bleak.BLEDevice]:
    """Scan for ELK-BLE devices."""
    print(f"Scanning for BLE devices ({duration}s)...")
    devices = await bleak.BleakScanner.discover(timeout=duration)
    elk_devices = []
    for dev in devices:
        name = dev.name or ""
        if "ELK" in name.upper() or "BLEDDM" in name.upper() or "BLEDOM" in name.upper():
            elk_devices.append(dev)
            print(f"  Found: {dev.address} - {dev.name} (RSSI: {dev.rssi})")
    if not elk_devices:
        print("  No ELK-BLE devices found.")
        # Show all devices for debugging
        print("\n  All visible devices:")
        for dev in sorted(devices, key=lambda d: d.rssi or -999, reverse=True):
            print(f"    {dev.address} - {dev.name or '(unknown)'} (RSSI: {dev.rssi})")
    return elk_devices


def notification_handler(sender: bleak.BleakGATTCharacteristic, data: bytearray) -> None:
    """Handle notifications from FFF4."""
    print(f"  << Notify from {sender.uuid}: {data.hex()} ({list(data)})")


async def send_command(mac: str, cmd_bytes: bytes, label: str) -> bool:
    """Connect to light and send a command via GATT write-without-response."""
    print(f"Connecting to {mac}...")
    try:
        async with bleak.BleakClient(mac, timeout=10.0) as client:
            print(f"  Connected: {client.is_connected}")

            # List services for debugging
            for service in client.services:
                print(f"  Service: {service.uuid}")
                for char in service.characteristics:
                    props = ", ".join(char.properties)
                    print(f"    Char: {char.uuid} [{props}] Handle: 0x{char.handle:04X}")

            # Subscribe to notifications on FFF4
            try:
                await client.start_notify(CHAR_NOTIFY_UUID, notification_handler)
                print(f"  Subscribed to FFF4 notifications")
            except Exception as e:
                print(f"  Warning: Could not subscribe to FFF4: {e}")

            # Try to read current value of FFF3
            try:
                current = await client.read_gatt_char(CHAR_WRITE_UUID)
                print(f"  Current FFF3 value: {current.hex()} ({list(current)})")
            except Exception as e:
                print(f"  Warning: Could not read FFF3: {e}")

            # Send command
            print(f"\n  Sending {label}: {cmd_bytes.hex()}")
            await client.write_gatt_char(
                CHAR_WRITE_UUID, cmd_bytes, response=False
            )
            print(f"  Sent successfully (write-without-response)")

            # Wait a moment for any notification
            await asyncio.sleep(1.0)

            # Try reading after command
            try:
                after = await client.read_gatt_char(CHAR_WRITE_UUID)
                print(f"  FFF3 value after: {after.hex()} ({list(after)})")
            except Exception as e:
                print(f"  Warning: Could not read FFF3 after: {e}")

            return True

    except bleak.exc.BleakDeviceNotFoundError:
        print(f"ERROR: Device {mac} not found. Try scanning first.", file=sys.stderr)
        return False
    except bleak.exc.BleakError as e:
        print(f"ERROR: BLE error: {e}", file=sys.stderr)
        return False
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return False


async def read_state(mac: str) -> bool:
    """Connect and read device state."""
    print(f"Connecting to {mac} (read-only)...")
    try:
        async with bleak.BleakClient(mac, timeout=10.0) as client:
            print(f"  Connected: {client.is_connected}")

            for service in client.services:
                print(f"\n  Service: {service.uuid}")
                for char in service.characteristics:
                    props = ", ".join(char.properties)
                    print(f"    Char: {char.uuid} [{props}] Handle: 0x{char.handle:04X}")
                    if "read" in char.properties:
                        try:
                            val = await client.read_gatt_char(char)
                            print(f"      Value: {val.hex()} ({list(val)})")
                            # Try to decode as UTF-8
                            try:
                                text = val.decode("utf-8")
                                print(f"      Text:  {text!r}")
                            except UnicodeDecodeError:
                                pass
                        except Exception as e:
                            print(f"      Read failed: {e}")

            return True
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return False


# ── CLI ──────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="ELK-BLEDDM ceiling light controller")
    parser.add_argument("command", choices=["on", "off", "brightness", "color", "white",
                                            "read", "scan"])
    parser.add_argument("args", nargs="*", type=int, help="Command arguments")
    parser.add_argument("--mac", default=DEFAULT_MAC, help=f"Device MAC (default: {DEFAULT_MAC})")
    args = parser.parse_args()

    if args.command == "scan":
        asyncio.run(scan_elk_devices())
        return

    if args.command == "read":
        ok = asyncio.run(read_state(args.mac))
        sys.exit(0 if ok else 1)

    if args.command == "on":
        cmd_bytes = cmd_on()
        label = "ON"
    elif args.command == "off":
        cmd_bytes = cmd_off()
        label = "OFF"
    elif args.command == "brightness":
        level = args.args[0] if args.args else 50
        cmd_bytes = cmd_brightness(level)
        label = f"BRIGHTNESS {level}"
    elif args.command == "color":
        if len(args.args) < 3:
            print("Usage: color R G B (0-255)", file=sys.stderr)
            sys.exit(1)
        cmd_bytes = cmd_color(args.args[0], args.args[1], args.args[2])
        label = f"COLOR ({args.args[0]}, {args.args[1]}, {args.args[2]})"
    elif args.command == "white":
        level = args.args[0] if args.args else 50
        cmd_bytes = cmd_white(level)
        label = f"WHITE {level}"
    else:
        parser.print_help()
        return

    ok = asyncio.run(send_command(args.mac, cmd_bytes, label))
    if ok:
        print("\nDone.")
    else:
        print("\nFailed.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
