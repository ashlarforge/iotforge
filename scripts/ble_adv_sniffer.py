#!/usr/bin/env python3
"""
BLE Advertisement Sniffer — captures raw HCI advertising reports.

Passively listens for BLE advertisements and logs them.
Use this to capture the exact packets a phone app sends to control BLE lights.

Usage:
    sudo python3 ble_adv_sniffer.py                    # sniff all ADVs
    sudo python3 ble_adv_sniffer.py --filter ELK       # filter by device name
    sudo python3 ble_adv_sniffer.py --mac BE:27:1F:00:12:79  # filter by MAC
    sudo python3 ble_adv_sniffer.py --duration 30      # sniff for 30 seconds
    sudo python3 ble_adv_sniffer.py --non-connectable  # only non-connectable ADVs

Requires root for raw HCI sockets.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import socket
import struct
import sys
import time
from datetime import datetime

# ── Constants ────────────────────────────────────────────────
AF_BLUETOOTH = 31
BTPROTO_HCI = 1
HCI_CHANNEL_RAW = 0
HCI_FILTER = 2  # socket option

# HCI event types
HCI_EVENT_PKT = 0x04
EVT_LE_META_EVENT = 0x3E
EVT_SUBEVENT_LE_ADV_REPORT = 0x02

# HCI OGF/OCF for LE scanning
OGF_LE_CTL = 0x08
OCF_LE_SET_SCAN_PARAMETERS = 0x000B
OCF_LE_SET_SCAN_ENABLE = 0x000C

# ADV types
ADV_TYPE_NAMES = {
    0x00: "ADV_IND",          # Connectable undirected
    0x01: "ADV_DIRECT_IND",   # Connectable directed
    0x02: "ADV_SCAN_IND",     # Scannable undirected
    0x03: "ADV_NONCONN_IND",  # Non-connectable undirected  <-- this is what lights use
    0x04: "SCAN_RSP",         # Scan response
}


class SockaddrHCI(ctypes.Structure):
    _fields_ = [
        ("hci_family", ctypes.c_ushort),
        ("hci_dev", ctypes.c_ushort),
        ("hci_channel", ctypes.c_ushort),
    ]


def open_hci_socket(hci_index: int = 0) -> socket.socket | None:
    """Open raw HCI socket bound to a specific adapter."""
    try:
        sock = socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)
        addr = SockaddrHCI(AF_BLUETOOTH, hci_index, HCI_CHANNEL_RAW)
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
        ret = libc.bind(sock.fileno(), ctypes.byref(addr), ctypes.sizeof(addr))
        if ret != 0:
            sock.close()
            print(f"ERROR: bind() returned {ret}", file=sys.stderr)
            return None

        # Set HCI filter to only receive events (type 0x04)
        # struct hci_filter { uint32_t type_mask; uint32_t event_mask[2]; uint16_t opcode; }
        # type_mask: bit 4 = HCI Event (1 << 4 = 16)
        # event_mask: bit 0x3E = LE Meta Event
        filter_bytes = bytearray(14)
        # type_mask: allow HCI_EVENT_PKT (bit 4)
        struct.pack_into("<I", filter_bytes, 0, 1 << HCI_EVENT_PKT)
        # event_mask[0]: allow EVT_LE_META_EVENT (bit 0x3E = 62)
        # event_mask is 2 x uint32 = 64 bits, bit 62 is in the second uint32 at bit 30
        struct.pack_into("<I", filter_bytes, 4, 0xFFFFFFFF)  # allow all events in first word
        struct.pack_into("<I", filter_bytes, 8, 0xFFFFFFFF)  # allow all events in second word
        # opcode filter: 0 = don't filter by opcode
        struct.pack_into("<H", filter_bytes, 12, 0)

        sock.setsockopt(0x1, HCI_FILTER, bytes(filter_bytes))  # SOL_HCI = 0x00
        # SOL_HCI is actually 0 on Linux
        try:
            sock.setsockopt(0, HCI_FILTER, bytes(filter_bytes))
        except OSError:
            pass  # try both SOL values

        sock.settimeout(1.0)
        return sock
    except (PermissionError, OSError) as e:
        print(f"ERROR: Cannot open HCI socket: {e}", file=sys.stderr)
        return None


def send_hci_command(sock: socket.socket, ogf: int, ocf: int, params: bytes = b"") -> bytes:
    """Send an HCI command and wait for response."""
    opcode = (ogf << 10) | ocf
    cmd = struct.pack("<BHB", 0x01, opcode, len(params)) + params
    sock.send(cmd)
    try:
        resp = sock.recv(1024)
        return resp
    except socket.timeout:
        return b""


def enable_le_scan(sock: socket.socket, enable: bool = True) -> bool:
    """Enable/disable LE passive scanning."""
    if enable:
        # Set scan parameters: passive scan, 10ms interval, 10ms window
        # LE_Set_Scan_Parameters: type=0(passive), interval=0x10(10ms), window=0x10(10ms),
        #   own_addr_type=0(public), filter=0(accept all)
        params = struct.pack("<BHHBB", 0x00, 0x0010, 0x0010, 0x00, 0x00)
        resp = send_hci_command(sock, OGF_LE_CTL, OCF_LE_SET_SCAN_PARAMETERS, params)
        if resp:
            print(f"  Scan params set (resp: {resp.hex()})")

    # LE_Set_Scan_Enable: enable=1/0, filter_duplicates=0(show all)
    params = struct.pack("<BB", 0x01 if enable else 0x00, 0x00)
    resp = send_hci_command(sock, OGF_LE_CTL, OCF_LE_SET_SCAN_ENABLE, params)
    if resp:
        # Check for command complete event
        if len(resp) >= 7 and resp[1] == EVT_LE_META_EVENT:
            pass  # might be a pending event
        print(f"  Scan {'enabled' if enable else 'disabled'} (resp: {resp.hex()})")
    return True


def parse_adv_report(data: bytes, offset: int) -> dict | None:
    """Parse a single LE Advertising Report from HCI event data."""
    if offset + 10 > len(data):
        return None

    evt_type = data[offset]
    addr_type = data[offset + 1]
    # Address is 6 bytes in reverse order
    addr_bytes = data[offset + 2:offset + 8]
    addr = ":".join(f"{b:02X}" for b in reversed(addr_bytes))
    data_len = data[offset + 8]

    if offset + 9 + data_len > len(data):
        return None

    adv_data = data[offset + 9:offset + 9 + data_len]

    # RSSI is signed byte after the data
    rssi_offset = offset + 9 + data_len
    rssi = None
    if rssi_offset < len(data):
        rssi = struct.unpack_from("<b", data, rssi_offset)[0]

    # Parse AD structures from advertising data
    ad_structures = []
    i = 0
    local_name = None
    while i < len(adv_data) - 1:
        ad_len = adv_data[i]
        if ad_len == 0 or i + 1 + ad_len > len(adv_data):
            break
        ad_type = adv_data[i + 1]
        ad_value = adv_data[i + 2:i + 1 + ad_len]
        ad_structures.append((ad_type, ad_value))

        # Extract device name (type 0x08 = shortened, 0x09 = complete)
        if ad_type in (0x08, 0x09):
            try:
                local_name = ad_value.decode("utf-8", errors="replace")
            except Exception:
                pass

        i += 1 + ad_len

    return {
        "evt_type": evt_type,
        "evt_type_name": ADV_TYPE_NAMES.get(evt_type, f"UNKNOWN(0x{evt_type:02X})"),
        "addr_type": "public" if addr_type == 0 else "random",
        "addr": addr,
        "data_len": data_len,
        "adv_data": adv_data,
        "rssi": rssi,
        "ad_structures": ad_structures,
        "local_name": local_name,
    }


def format_report(report: dict, verbose: bool = False) -> str:
    """Format an advertising report for display."""
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    name = report["local_name"] or ""
    rssi_str = f"{report['rssi']}dBm" if report["rssi"] is not None else "?"

    line = (
        f"[{ts}] {report['evt_type_name']:20s} "
        f"{report['addr']} ({report['addr_type']:6s}) "
        f"RSSI={rssi_str:>8s} "
        f"len={report['data_len']:>2d} "
    )
    if name:
        line += f'name="{name}" '

    # Always show raw advertising data hex
    line += f"data={report['adv_data'].hex()}"

    if verbose and report["ad_structures"]:
        line += "\n  AD structures:"
        for ad_type, ad_value in report["ad_structures"]:
            line += f"\n    type=0x{ad_type:02X} len={len(ad_value)} data={ad_value.hex()}"

    return line


def main() -> None:
    parser = argparse.ArgumentParser(description="BLE Advertisement Sniffer")
    parser.add_argument("--hci", type=int, default=0, help="HCI adapter index")
    parser.add_argument("--duration", type=int, default=60, help="Sniff duration in seconds")
    parser.add_argument("--filter", type=str, help="Filter by device name substring")
    parser.add_argument("--mac", type=str, help="Filter by MAC address")
    parser.add_argument("--non-connectable", action="store_true",
                        help="Only show non-connectable ADVs (type 0x03)")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Show AD structure details")
    parser.add_argument("--raw", action="store_true",
                        help="Show full raw HCI event hex")
    args = parser.parse_args()

    print(f"Opening HCI{args.hci} for passive LE scanning...")
    sock = open_hci_socket(args.hci)
    if sock is None:
        sys.exit(1)

    print("Enabling LE passive scan...")
    enable_le_scan(sock, True)

    print(f"\nSniffing BLE advertisements for {args.duration}s...")
    if args.filter:
        print(f"  Name filter: '{args.filter}'")
    if args.mac:
        print(f"  MAC filter: {args.mac.upper()}")
    if args.non_connectable:
        print("  Only non-connectable ADVs (type 0x03)")
    print("-" * 120)

    start = time.time()
    count = 0
    seen_macs: dict[str, int] = {}

    try:
        while time.time() - start < args.duration:
            try:
                raw = sock.recv(1024)
            except socket.timeout:
                continue

            if len(raw) < 4:
                continue

            # HCI event packet: type(1) + event_code(1) + param_len(1) + params...
            pkt_type = raw[0]
            if pkt_type != HCI_EVENT_PKT:
                continue

            event_code = raw[1]
            # param_len = raw[2]

            if event_code != EVT_LE_META_EVENT:
                continue

            if len(raw) < 5:
                continue

            # LE Meta Event: subevent(1) + ...
            subevent = raw[3]
            if subevent != EVT_SUBEVENT_LE_ADV_REPORT:
                continue

            # LE Advertising Report: num_reports(1) + reports...
            num_reports = raw[4]
            offset = 5

            for _ in range(num_reports):
                report = parse_adv_report(raw, offset)
                if report is None:
                    break

                # Advance offset: 9 + data_len + 1 (RSSI)
                offset += 9 + report["data_len"] + 1

                # Apply filters
                if args.mac and report["addr"].upper() != args.mac.upper():
                    continue
                if args.filter and (
                    report["local_name"] is None
                    or args.filter.lower() not in report["local_name"].lower()
                ):
                    continue
                if args.non_connectable and report["evt_type"] != 0x03:
                    continue

                count += 1
                seen_macs[report["addr"]] = seen_macs.get(report["addr"], 0) + 1

                print(format_report(report, verbose=args.verbose))
                if args.raw:
                    print(f"  RAW: {raw.hex()}")

    except KeyboardInterrupt:
        print("\n\nInterrupted.")
    finally:
        print(f"\n{'=' * 120}")
        print(f"Captured {count} advertisements from {len(seen_macs)} unique devices "
              f"in {time.time() - start:.1f}s")
        if seen_macs:
            print("\nDevice summary:")
            for mac, n in sorted(seen_macs.items(), key=lambda x: -x[1]):
                print(f"  {mac}: {n} advertisements")

        print("\nDisabling scan...")
        enable_le_scan(sock, False)
        sock.close()
        print("Done.")


if __name__ == "__main__":
    main()
