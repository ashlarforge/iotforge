#!/usr/bin/env python3
"""
LampSmart Pro ceiling light controller — implements the ha-ble-adv protocol.

Supports LampSmart Pro V1, V2, and V3 protocols as documented in
NicoIIT/ha-ble-adv. Sends commands via BlueZ MGMT BLE advertising API.

Usage:
    sudo python3 lampsmart_pro.py pair          # pair with light (REQUIRED first)
    sudo python3 lampsmart_pro.py on            # turn on
    sudo python3 lampsmart_pro.py off           # turn off
    sudo python3 lampsmart_pro.py --version v1  # force protocol version
    sudo python3 lampsmart_pro.py --version v2
    sudo python3 lampsmart_pro.py --version v3
    sudo python3 lampsmart_pro.py --version all on  # try all versions

Requires root for MGMT sockets.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import json
import os
import random
import socket
import struct
import sys
import time
from binascii import crc_hqx
from pathlib import Path

# ── BLE Constants ────────────────────────────────────────────
AF_BLUETOOTH = 31
BTPROTO_HCI = 1
HCI_DEV_NONE = 0xFFFF
HCI_CHANNEL_CONTROL = 3
MGMT_OP_ADD_ADVERTISING = 0x003E
MGMT_OP_REMOVE_ADVERTISING = 0x003F

CONFIG_FILE = Path(__file__).parent / ".lampsmart_pro_config.json"


# ── Protocol crypto (from ha-ble-adv utils.py) ───────────────

def whiten(buffer: bytes, seed: int) -> bytes:
    """Whiten/unwhiten buffer with LFSR seed (polynomial 0x11, 7-bit)."""
    obuf = []
    r = seed
    for val in buffer:
        b = 0
        for j in range(8):
            r <<= 1
            if r & 0x80:
                r ^= 0x11
                b |= 1 << j
            r &= 0x7F
        obuf.append(val ^ b)
    return bytes(obuf)


def reverse_byte(x: int) -> int:
    """Reverse bits in a single byte."""
    x = ((x & 0x55) << 1) | ((x & 0xAA) >> 1)
    x = ((x & 0x33) << 2) | ((x & 0xCC) >> 2)
    return ((x & 0x0F) << 4) | ((x & 0xF0) >> 4)


def reverse_all(buffer: bytes) -> bytes:
    """Reverse all bytes in buffer."""
    return bytes([reverse_byte(x) for x in buffer])


# ── V2 XBOXES substitution table ─────────────────────────────

XBOXES = [
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
]


# ── LampSmart Pro V1 Encoder ─────────────────────────────────

V1_PREFIX = bytes([0xAA, 0x98, 0x43, 0xAF, 0x0B, 0x46, 0x46, 0x46])
V1_CRC2_SEED = 0xA5BE  # = crc_hqx([0x98, 0x43, 0xAF, 0x0B, 0x46], 0xFFFF)


def v1_build_header() -> bytes:
    """Build V1 header: [0x77, 0xF8] + whiten(reverse_all(PREFIX), 0x6F)."""
    return bytes([0x77, 0xF8]) + whiten(reverse_all(V1_PREFIX), 0x6F)


def v1_encrypt(body: bytes) -> bytes:
    """V1 encrypt: append CRC2, reverse all, whiten with seed 0x0C."""
    crc2 = crc_hqx(body, V1_CRC2_SEED)
    return whiten(reverse_all(body + crc2.to_bytes(2, "big")), 0x0C)


def v1_build_body(cmd: int, config_id: int, index: int, tx_count: int,
                  seed: int, arg0: int = 0, arg1: int = 0,
                  param: int = 0) -> bytes:
    """Build V1 readable body (14 bytes before CRC2)."""
    # For pair cmd (0x28), arg0/arg1 come from config_id, arg2=0x81
    # For other cmds, arg2=0 (arg2_only_on_pair=True for LampSmart V1)
    is_pair = (cmd == 0x28)
    uid = ((config_id & 0xF0FF) | ((index & 0x0F) << 8)).to_bytes(2, "little")
    a0 = (config_id & 0xFF) if is_pair else arg0
    a1 = ((config_id >> 8) & 0xF0) if is_pair else arg1
    a2 = 0x81 if is_pair else 0  # _arg2=0x81 for LampSmart V1, only on pair
    seed8 = seed & 0xFF
    r1 = seed8 ^ ((config_id >> 16) & 0xFF)
    r2 = seed8

    buf = bytearray()
    buf.append(cmd)
    buf += uid
    buf.append(a0)
    buf.append(a1)
    buf.append(a2)
    buf.append(tx_count)
    buf.append(param)
    buf.append(r1)
    buf.append(r2)
    buf += seed.to_bytes(2, "big")
    # CRC16 CCITT over the 12 bytes, seed = seed ^ 0xFFFF
    crc = crc_hqx(bytes(buf), seed ^ 0xFFFF)
    buf += crc.to_bytes(2, "big")
    return bytes(buf)  # 14 bytes


def v1_build_adv(cmd: int, config_id: int, index: int = 0, tx_count: int = 1,
                 seed: int = 0, arg0: int = 0, arg1: int = 0,
                 param: int = 0) -> bytes:
    """Build complete V1 BLE advertisement raw data."""
    if seed == 0:
        seed = random.randint(1, 0xFFF5)
    body = v1_build_body(cmd, config_id, index, tx_count, seed, arg0, arg1, param)
    encrypted = v1_encrypt(body)
    header = v1_build_header()
    raw = header + encrypted
    # BLE AD structure: [0x02, 0x01, 0x19] + [len+1, 0x03] + raw
    return bytes([0x02, 0x01, 0x19, len(raw) + 1, 0x03]) + raw


# ── LampSmart Pro V2 Encoder ─────────────────────────────────

V2_DEVICE_TYPE = 0x0100
V2_PREFIX_ANDROID = bytes([0x10, 0x80, 0x00])
V3_PREFIX_ANDROID = bytes([0x30, 0x80, 0x00])
V3_PREFIX_IOS = bytes([0x21, 0x80, 0x00])


def v2_whiten(buffer: bytes, seed: int, prefix_byte1: int) -> bytes:
    """V2 whitening using XBOXES substitution table."""
    salt = (prefix_byte1 & 0x3) << 5
    obuf = []
    for i, val in enumerate(buffer):
        obuf.append(XBOXES[((seed + i + 9) & 0x1F) + salt] ^ seed ^ val)
    return bytes(obuf)


def v2_encrypt(prefix: bytes, body: bytes, seed: int, with_sign: bool = False) -> bytes:
    """V2 encrypt: prefix + body, XBOXES whitening, CRC16."""
    decoded = bytearray(prefix) + bytearray(body)
    # Add sign placeholder (2 bytes)
    if with_sign:
        try:
            from Crypto.Cipher import AES
            tx_count = decoded[len(prefix)]  # first byte of body is tx_count
            key = bytes([
                seed & 0xFF, (seed >> 8) & 0xFF, tx_count,
                0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16
            ])
            cipher = AES.new(key, AES.MODE_ECB)
            # Sign over bytes 1..16 of the decoded buffer (prefix[1:] + body[:13])
            sign_data = bytes(decoded[1:17])
            ciphertext = cipher.encrypt(sign_data)
            sign = int.from_bytes(ciphertext[0:2], "little")
            if sign == 0:
                sign = 0xFFFF
        except ImportError:
            sign = 0
    else:
        sign = 0

    decoded += sign.to_bytes(2, "little")
    decoded.append(0)  # padding byte

    # Whiten bytes 2+ (prefix[2:] + body + sign + padding)
    whitened = bytearray(decoded[0:2]) + bytearray(v2_whiten(bytes(decoded[2:]), seed & 0xFF, prefix[1]))
    # Append seed and CRC
    whitened += seed.to_bytes(2, "little")
    crc = crc_hqx(bytes(whitened), seed ^ 0xFFFF)
    whitened += crc.to_bytes(2, "big")
    return bytes(whitened)


def v2_build_body(cmd: int, config_id: int, index: int, tx_count: int,
                  seed: int, arg0: int = 0, arg1: int = 0,
                  arg2: int = 0, param: int = 0) -> bytes:
    """Build V2 readable body."""
    dt = V2_DEVICE_TYPE.to_bytes(2, "little")
    uid = config_id.to_bytes(4, "little")
    return bytes([tx_count, *dt, *uid, index, cmd, 0, param, arg0, arg1, arg2])


def v2_build_adv(cmd: int, config_id: int, prefix: bytes,
                 with_sign: bool = False, index: int = 0,
                 tx_count: int = 1, seed: int = 0,
                 arg0: int = 0, arg1: int = 0, arg2: int = 0,
                 param: int = 0) -> bytes:
    """Build complete V2/V3 BLE advertisement raw data."""
    if seed == 0:
        seed = random.randint(1, 0xFFF5)
    body = v2_build_body(cmd, config_id, index, tx_count, seed, arg0, arg1, arg2, param)
    # Body goes into decoded buffer: prefix + body_with_seed
    body_with_seed = body + seed.to_bytes(2, "little")
    encrypted = v2_encrypt(prefix, body, seed, with_sign)
    # Header for V2/V3: [0xF0, 0x08]
    header = bytes([0xF0, 0x08])
    raw = header + encrypted
    # BLE AD structure: [0x02, 0x01, 0x19] + [len+1, 0x03] + raw
    return bytes([0x02, 0x01, 0x19, len(raw) + 1, 0x03]) + raw


# ── V1aa (iOS variant) ───────────────────────────────────────

V1AA_PREFIX = bytes([0x55]) + V1_PREFIX


def v1aa_build_header() -> bytes:
    """Build V1aa header: [0xF9, 0x08] + whiten(reverse_all(V1AA_PREFIX), 0x6F)."""
    return bytes([0xF9, 0x08]) + whiten(reverse_all(V1AA_PREFIX), 0x6F)


def v1aa_encrypt(body: bytes) -> bytes:
    """V1aa encrypt: append 0xAA marker, reverse all, whiten with seed 0x2B."""
    return whiten(reverse_all(body + bytes([0xAA])), 0x2B)


def v1aa_build_adv(cmd: int, config_id: int, index: int = 0, tx_count: int = 1,
                   seed: int = 0, arg0: int = 0, arg1: int = 0,
                   param: int = 0) -> bytes:
    """Build V1aa (iOS) BLE advertisement."""
    if seed == 0:
        seed = random.randint(1, 0xFFF5)
    body = v1_build_body(cmd, config_id, index, tx_count, seed, arg0, arg1, param)
    encrypted = v1aa_encrypt(body)
    header = v1aa_build_header()
    raw = header + encrypted
    return bytes([0x02, 0x01, 0x19, len(raw) + 1, 0x03]) + raw


# ── MGMT BLE advertising sender ──────────────────────────────

class SockaddrHCI(ctypes.Structure):
    _fields_ = [
        ("hci_family", ctypes.c_ushort),
        ("hci_dev", ctypes.c_ushort),
        ("hci_channel", ctypes.c_ushort),
    ]


def open_mgmt_socket() -> socket.socket | None:
    """Open BlueZ MGMT socket."""
    try:
        sock = socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)
        addr = SockaddrHCI(AF_BLUETOOTH, HCI_DEV_NONE, HCI_CHANNEL_CONTROL)
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
        ret = libc.bind(sock.fileno(), ctypes.byref(addr), ctypes.sizeof(addr))
        if ret != 0:
            sock.close()
            return None
        sock.settimeout(2.0)
        return sock
    except (PermissionError, OSError) as e:
        print(f"ERROR: Cannot open MGMT socket: {e}", file=sys.stderr)
        return None


def mgmt_cmd(sock: socket.socket, opcode: int, index: int, params: bytes = b"") -> int:
    """Send MGMT command, return status."""
    hdr = struct.pack("<HHH", opcode, index, len(params))
    sock.send(hdr + params)
    try:
        resp = sock.recv(1024)
        if len(resp) >= 9:
            return resp[8]
        return -1
    except socket.timeout:
        return -2


def send_adv_mgmt(adv_data: bytes, hci_index: int = 0, duration_s: int = 2,
                  repeat: int = 3) -> bool:
    """Send BLE advertisement via MGMT API."""
    sock = open_mgmt_socket()
    if sock is None:
        print("ERROR: Need root for MGMT socket.", file=sys.stderr)
        return False

    instance = 1

    for i in range(repeat):
        # Remove leftover
        mgmt_cmd(sock, MGMT_OP_REMOVE_ADVERTISING, hci_index, struct.pack("<B", instance))
        time.sleep(0.02)

        # Build MGMT Add Advertising payload
        payload = struct.pack(
            "<BIHHBB",
            instance,
            0x00000000,   # flags
            duration_s,   # duration (seconds)
            0,            # timeout (0 = no timeout)
            len(adv_data),  # adv_data_len
            0,            # scan_rsp_len
        )
        payload += adv_data

        status = mgmt_cmd(sock, MGMT_OP_ADD_ADVERTISING, hci_index, payload)
        if status == 0:
            print(f"  Burst #{i+1}: ADV active ({duration_s}s)")
        else:
            print(f"  Burst #{i+1}: status 0x{status & 0xFF:02X}")

        time.sleep(duration_s + 0.5)

        # Remove
        mgmt_cmd(sock, MGMT_OP_REMOVE_ADVERTISING, hci_index, struct.pack("<B", instance))
        time.sleep(0.05)

    sock.close()
    return True


# ── Config management ─────────────────────────────────────────

def load_config() -> dict:
    """Load or create config."""
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    # Generate new config
    config = {
        "config_id": random.randint(0x100000, 0xFFFFFF),
        "tx_count": 0,
        "seed": 0,
    }
    save_config(config)
    return config


def save_config(config: dict) -> None:
    """Save config."""
    CONFIG_FILE.write_text(json.dumps(config, indent=2))


# ── Main ──────────────────────────────────────────────────────

VERSIONS = {
    "v1": "LampSmart Pro V1 (Android)",
    "v1aa": "LampSmart Pro V1aa (iOS)",
    "v2": "LampSmart Pro V2 (Android)",
    "v3": "LampSmart Pro V3 (Android)",
    "v3ios": "LampSmart Pro V3 (iOS)",
}


def build_adv_for_version(version: str, cmd: int, config_id: int,
                          index: int, tx_count: int, seed: int,
                          **kwargs) -> bytes:
    """Build advertisement for a specific protocol version."""
    if version == "v1":
        return v1_build_adv(cmd, config_id, index, tx_count, seed, **kwargs)
    elif version == "v1aa":
        return v1aa_build_adv(cmd, config_id, index, tx_count, seed, **kwargs)
    elif version == "v2":
        return v2_build_adv(cmd, config_id, V2_PREFIX_ANDROID, False, index, tx_count, seed, **kwargs)
    elif version == "v3":
        return v2_build_adv(cmd, config_id, V3_PREFIX_ANDROID, True, index, tx_count, seed, **kwargs)
    elif version == "v3ios":
        return v2_build_adv(cmd, config_id, V3_PREFIX_IOS, True, index, tx_count, seed, **kwargs)
    else:
        raise ValueError(f"Unknown version: {version}")


def main() -> None:
    parser = argparse.ArgumentParser(description="LampSmart Pro BLE ADV controller")
    parser.add_argument("command", choices=["pair", "on", "off", "cold", "warm", "dual", "toggle"])
    parser.add_argument("level", nargs="?", type=int, default=128,
                        help="Brightness 0-255 (for cold/warm/dual)")
    parser.add_argument("--version", "-v", default="all",
                        choices=["v1", "v1aa", "v2", "v3", "v3ios", "all"],
                        help="Protocol version (default: all)")
    parser.add_argument("--hci", type=int, default=0, help="HCI adapter index")
    parser.add_argument("--repeat", type=int, default=3, help="ADV burst repeats")
    parser.add_argument("--duration", type=int, default=3, help="ADV duration per burst (seconds)")
    parser.add_argument("--index", type=int, default=0, help="Light index (0-15)")
    args = parser.parse_args()

    config = load_config()
    config_id = config["config_id"]
    tx_count = config["tx_count"]
    seed = random.randint(1, 0xFFF5)

    print(f"Config ID: 0x{config_id:06X}")
    print(f"TX count: {tx_count}")
    print(f"Seed: 0x{seed:04X}")

    # Map command to protocol command code
    cmd_map = {
        "pair": 0x28,
        "on": 0x10,
        "off": 0x11,
        "toggle": 0x09,
    }

    kwargs: dict = {}
    if args.command in cmd_map:
        cmd = cmd_map[args.command]
    elif args.command in ("cold", "warm", "dual"):
        cmd = 0x21
        level = max(0, min(255, args.level))
        if args.command == "cold":
            kwargs = {"arg0": level, "arg1": 0}
        elif args.command == "warm":
            kwargs = {"arg0": 0, "arg1": level}
        else:
            kwargs = {"arg0": level, "arg1": level}
    else:
        parser.print_help()
        return

    versions = list(VERSIONS.keys()) if args.version == "all" else [args.version]

    for ver in versions:
        tx_count = (tx_count + 1) % 125
        print(f"\n{'='*60}")
        print(f"Trying {VERSIONS[ver]} (tx={tx_count})")
        print(f"{'='*60}")

        adv_data = build_adv_for_version(
            ver, cmd, config_id, args.index, tx_count, seed, **kwargs
        )
        print(f"ADV packet ({len(adv_data)} bytes): {adv_data.hex()}")

        ok = send_adv_mgmt(adv_data, args.hci, args.duration, args.repeat)
        if not ok:
            print(f"Failed to send {ver}")
            break

    # Update config
    config["tx_count"] = tx_count
    save_config(config)
    print(f"\nConfig saved (tx_count={tx_count})")


if __name__ == "__main__":
    main()
