"""hw-inv: a small hardware inventory.

Each physical device has a name, notes and any number of identifiers
(usb=VID:PID:SERIAL, mac=..., imei=..., serial=..., adb=...).
Connected USB devices are matched against the inventory by their identifiers.
"""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from pip_vm_hostpath import NotShared, hostpath

# The host's USB devices. Under pip-vm the app is installed with `--share /sys`, which is mounted aside
# (the guest has its own /sys) and found through hostpath; on the host this is just /sys.
SYS_USB = "/sys/bus/usb/devices"

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    notes TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS identifiers (
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    UNIQUE (kind, value)
);
"""


# ---------------------------------------------------------------- database

def db_path():
    """$HW_INV_DB, or ~/.config/hw-inv/hw-inv.db: under pip-vm, ~/.config/<app> is the directory shared
    with the VM read-write, so it is where the inventory survives between runs."""
    if os.environ.get("HW_INV_DB"):
        return Path(os.environ["HW_INV_DB"])
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "hw-inv" / "hw-inv.db"


def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def get_device(db, name):
    row = db.execute("SELECT * FROM devices WHERE name = ?", (name,)).fetchone()
    if row is None:
        sys.exit(f"hw-inv: no device named {name!r}")
    return row


def device_ids(db, device_id):
    return [(r["kind"], r["value"]) for r in db.execute(
        "SELECT kind, value FROM identifiers WHERE device_id = ? ORDER BY kind, value",
        (device_id,))]


def normalise(kind, value):
    kind = kind.strip().lower()
    value = value.strip()
    if kind in ("mac", "usb", "usb-model", "usb-product"):
        value = value.lower()
    return kind, value


def parse_id(text):
    if "=" not in text:
        sys.exit(f"hw-inv: identifier must look like kind=value, got {text!r}")
    kind, value = text.split("=", 1)
    if not kind or not value:
        sys.exit(f"hw-inv: identifier must look like kind=value, got {text!r}")
    return normalise(kind, value)


def add_ids(db, device_id, ids):
    for kind, value in ids:
        owner = db.execute(
            "SELECT d.name, d.id FROM identifiers i JOIN devices d ON d.id = i.device_id "
            "WHERE i.kind = ? AND i.value = ?", (kind, value)).fetchone()
        if owner and owner["id"] != device_id:
            sys.exit(f"hw-inv: {kind}={value} already belongs to {owner['name']!r}")
        db.execute("INSERT OR IGNORE INTO identifiers (device_id, kind, value) VALUES (?, ?, ?)",
                    (device_id, kind, value))


# ---------------------------------------------------------------- usb

def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


_usb_ids = None


def usb_ids_names(vid, pid):
    """Vendor and product names from the usb.ids database, if installed."""
    global _usb_ids
    if _usb_ids is None:
        _usb_ids = {}
        for name in ("/usr/share/misc/usb.ids", "/usr/share/hwdata/usb.ids",
                     "/var/lib/usbutils/usb.ids"):
            try:
                f = hostpath(name)
            except NotShared:   # optional: only names devices whose own strings are missing
                continue
            if f.exists():
                vendor = None
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if line.startswith("#") or not line.strip():
                            continue
                        if line.startswith("C "):  # device classes follow; stop
                            break
                        if not line.startswith("\t"):
                            vendor = line[:4].lower()
                            _usb_ids[vendor] = line[6:].strip()
                        elif not line.startswith("\t\t") and vendor:
                            _usb_ids[f"{vendor}:{line[1:5].lower()}"] = line[7:].strip()
                break
    return _usb_ids.get(vid, ""), _usb_ids.get(f"{vid}:{pid}", "")


def usb_root():
    try:
        return hostpath(SYS_USB)
    except NotShared:
        sys.exit("hw-inv: the host's /sys is not shared with this pip-vm jail; "
                 "install it with: pip-vm install --share /sys ...")


def usb_device(port):
    """Describe the USB device at a sysfs port path such as 1-1.4.3."""
    d = usb_root() / port
    vid, pid = _read(d / "idVendor").lower(), _read(d / "idProduct").lower()
    if not vid:
        return None
    db_vendor, db_product = usb_ids_names(vid, pid)
    macs, nets, ttys = [], [], []
    for net in sorted(d.glob("*/net/*")):
        nets.append(net.name)
        mac = _read(net / "address").lower()
        if mac and mac != "00:00:00:00:00:00":
            macs.append(mac)
    for tty in sorted(set(d.glob("*/tty/*")) | set(d.glob("*/tty*"))):
        if tty.name.startswith("tty") and tty.name != "tty":
            ttys.append(tty.name)
    hub = _read(d / "bDeviceClass") == "09"
    return {
        "port": port,
        "vid": vid,
        "pid": pid,
        "serial": _read(d / "serial"),
        "manufacturer": _read(d / "manufacturer") or db_vendor,
        "product": _read(d / "product") or db_product,
        "hub": hub,
        "speed_mbps": _read(d / "speed"),
        "net": nets,
        "macs": macs,
        "tty": sorted(set(ttys)),
    }


def usb_devices(include_hubs=False):
    out = []
    root = usb_root()
    if not root.exists():
        return out
    for d in root.iterdir():
        name = d.name
        if name.startswith("usb") or ":" in name:  # root hubs, interfaces
            continue
        info = usb_device(name)
        if info and (include_hubs or not info["hub"]):
            out.append(info)
    return sorted(out, key=lambda i: [int(p) if p.isdigit() else p
                                      for p in i["port"].replace("-", ".").split(".")])


def usb_identifiers(info):
    """Identifiers to record for a connected device, most specific first.

    Without a serial, two devices of one model look the same over USB, so the product string is kept
    with the IDs (it differs between, say, two receivers that share a chip). It is still only as good
    as the product string: identical devices need a MAC or some other identifier to tell them apart.
    """
    ids = []
    if info["serial"]:
        ids.append(("usb", f"{info['vid']}:{info['pid']}:{info['serial'].lower()}"))
    ids += [("mac", m) for m in info["macs"]]
    if not info["serial"]:
        ids.append(("usb-product", f"{info['vid']}:{info['pid']}:{info['product'].lower()}"))
    return ids


def match_identifiers(info):
    """Identifiers to look a connected device up by, strongest first (usb-model, entered by hand, last)."""
    return usb_identifiers(info) + [("usb-model", f"{info['vid']}:{info['pid']}")]


def match(db, info):
    """Return (device name, how) for a connected device, or (None, None)."""
    for kind, value in match_identifiers(info):
        rows = db.execute(
            "SELECT d.name FROM identifiers i JOIN devices d ON d.id = i.device_id "
            "WHERE i.kind = ? AND i.value = ?", (kind, value)).fetchall()
        if len(rows) == 1:
            return rows[0]["name"], kind
    return None, None


# ---------------------------------------------------------------- commands

def cmd_usb(args):
    db = connect()
    devices = usb_devices(include_hubs=args.hubs)
    for info in devices:
        info["device"], info["matched_by"] = match(db, info)
    if args.unknown:
        devices = [i for i in devices if not i["device"]]
    if args.json:
        print(json.dumps(devices, indent=2))
        return
    for i in devices:
        name = i["device"] or "?"
        if i["matched_by"] in ("usb-model", "usb-product"):
            name += f" ({i['matched_by']})"
        extra = " ".join(filter(None, [
            f"serial={i['serial']}" if i["serial"] else "",
            " ".join(f"{n}={m}" for n, m in zip(i["net"], i["macs"])),
            " ".join(i["tty"]),
        ]))
        desc = f"{i['manufacturer']} {i['product']}".strip()
        print(f"{i['port']:<16} {i['vid']}:{i['pid']}  {name:<22} {desc}  {extra}".rstrip())


def cmd_add(args):
    db = connect()
    ids = [parse_id(t) for t in args.id]
    notes = args.note or ""
    if args.port:
        info = usb_device(args.port)
        if info is None:
            sys.exit(f"hw-inv: no USB device at port {args.port}")
        ids = usb_identifiers(info) + ids
        if not notes:
            notes = f"{info['manufacturer']} {info['product']}".strip()
    try:
        cur = db.execute("INSERT INTO devices (name, notes) VALUES (?, ?)", (args.name, notes))
    except sqlite3.IntegrityError:
        sys.exit(f"hw-inv: a device named {args.name!r} already exists")
    add_ids(db, cur.lastrowid, ids)
    db.commit()
    print_device(db, get_device(db, args.name))


def cmd_id(args):
    db = connect()
    dev = get_device(db, args.name)
    if args.remove:
        for kind, value in (parse_id(t) for t in args.ids):
            db.execute("DELETE FROM identifiers WHERE device_id = ? AND kind = ? AND value = ?",
                        (dev["id"], kind, value))
    else:
        add_ids(db, dev["id"], [parse_id(t) for t in args.ids])
    db.commit()
    print_device(db, dev)


def cmd_note(args):
    db = connect()
    dev = get_device(db, args.name)
    notes = " ".join(args.text)
    if args.append and dev["notes"]:
        notes = dev["notes"] + "\n" + notes
    db.execute("UPDATE devices SET notes = ? WHERE id = ?", (notes, dev["id"]))
    db.commit()
    print_device(db, get_device(db, args.name))


def cmd_rename(args):
    db = connect()
    dev = get_device(db, args.name)
    try:
        db.execute("UPDATE devices SET name = ? WHERE id = ?", (args.new_name, dev["id"]))
    except sqlite3.IntegrityError:
        sys.exit(f"hw-inv: a device named {args.new_name!r} already exists")
    db.commit()


def cmd_rm(args):
    db = connect()
    dev = get_device(db, args.name)
    db.execute("DELETE FROM devices WHERE id = ?", (dev["id"],))
    db.commit()


def device_dict(db, dev):
    return {"name": dev["name"], "notes": dev["notes"], "created": dev["created"],
            "ids": [{"kind": k, "value": v} for k, v in device_ids(db, dev["id"])]}


def print_device(db, dev):
    print(dev["name"])
    for line in dev["notes"].splitlines():
        print(f"  # {line}")
    for kind, value in device_ids(db, dev["id"]):
        print(f"  {kind}={value}")


def cmd_show(args):
    db = connect()
    dev = get_device(db, args.name)
    if args.json:
        print(json.dumps(device_dict(db, dev), indent=2))
    else:
        print_device(db, dev)


def cmd_list(args):
    db = connect()
    devs = db.execute("SELECT * FROM devices ORDER BY name").fetchall()
    if args.json:
        print(json.dumps([device_dict(db, d) for d in devs], indent=2))
        return
    for d in devs:
        first = d["notes"].splitlines()[0] if d["notes"] else ""
        print(f"{d['name']:<24} {first}")


def cmd_find(args):
    db = connect()
    pattern = f"%{args.text.lower()}%"
    rows = db.execute(
        "SELECT DISTINCT d.* FROM devices d LEFT JOIN identifiers i ON i.device_id = d.id "
        "WHERE lower(d.name) LIKE ? OR lower(d.notes) LIKE ? OR lower(i.value) LIKE ? "
        "ORDER BY d.name", (pattern, pattern, pattern)).fetchall()
    if args.json:
        print(json.dumps([device_dict(db, d) for d in rows], indent=2))
        return
    for d in rows:
        print_device(db, d)


def build_parser():
    p = argparse.ArgumentParser(prog="hw-inv", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("usb", help="list connected USB devices and match them to the inventory")
    s.add_argument("--unknown", action="store_true", help="only devices not in the inventory")
    s.add_argument("--hubs", action="store_true", help="include USB hubs")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_usb)

    s = sub.add_parser("add", help="add a device")
    s.add_argument("name")
    s.add_argument("--port", help="take identifiers from the USB device at this port (see `hw-inv usb`)")
    s.add_argument("--id", action="append", default=[], metavar="KIND=VALUE",
                   help="identifier, e.g. mac=aa:bb:.. imei=.. serial=.. (repeatable)")
    s.add_argument("--note", help="free-text notes (defaults to the USB product name)")
    s.set_defaults(func=cmd_add)

    s = sub.add_parser("id", help="add (or with -r remove) identifiers on a device")
    s.add_argument("name")
    s.add_argument("ids", nargs="+", metavar="KIND=VALUE")
    s.add_argument("-r", "--remove", action="store_true")
    s.set_defaults(func=cmd_id)

    s = sub.add_parser("note", help="set a device's notes")
    s.add_argument("name")
    s.add_argument("text", nargs="+")
    s.add_argument("-a", "--append", action="store_true", help="add a line instead of replacing")
    s.set_defaults(func=cmd_note)

    s = sub.add_parser("show", help="show a device")
    s.add_argument("name")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("list", help="list devices")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("find", help="search names, notes and identifiers")
    s.add_argument("text")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_find)

    s = sub.add_parser("rename", help="rename a device")
    s.add_argument("name")
    s.add_argument("new_name")
    s.set_defaults(func=cmd_rename)

    s = sub.add_parser("rm", help="delete a device and its identifiers")
    s.add_argument("name")
    s.set_defaults(func=cmd_rm)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
