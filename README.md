# hw-inv
A small hardware inventory. Remember hardware devices, name them, keep notes on them.

L I N U X.

Each physical device gets a name, notes and any number of
identifiers: `usb=VID:PID:SERIAL`, `mac=...`, `imei=...`, `serial=...`, `adb=...`.
Connected USB devices are matched against the inventory, so `hw-inv usb` tells you
*which* of your devices is plugged in where.

Standard library only. Linux (reads `/sys/bus/usb/devices`).

AI-generated and unreviewed. Can run in a readonly jail on linux

## Usage

```
hw-inv usb                       # what's plugged in, and which known device each is
hw-inv usb --unknown             # only devices not yet in the inventory
hw-inv add pixel-8a --port 1-1.2.4.4.4.4 --id imei=...
hw-inv add tplink-2 --id mac=ec:75:0c:53:2b:d7 --note "5GHz AP 'computer' on the router"
hw-inv id pixel-8a adb=47021JEKB02740
hw-inv id pixel-8a -r adb=47021JEKB02740
hw-inv note tplink-2 -a "lives on router hub port 3"
hw-inv show pixel-8a [--json]
hw-inv list [--json]
hw-inv find 2b:d7
hw-inv rename tplink-2 router-5g-dongle
hw-inv rm old-thing
```

`--port` reads identifiers from the device at that USB port: `usb=VID:PID:SERIAL` when the
device has a serial, otherwise `usb-product=VID:PID:PRODUCT` (which tells apart devices that share
a chip but not a product string), plus the MAC address of any network interface it provides.
`usb-model=VID:PID`, added by hand, only identifies the model and is matched last.

## Database

SQLite at `$HW_INV_DB`, or `~/.config/hw-inv/hw-inv.db` (under pip-vm, `~/.config/<app>` is the
directory shared with the jail, so the inventory lives there).

## pip-vm

    pip-vm install --podman --share /sys ~/mine/hw-inv

Unfortunately QEMU's 9p mount sharing does not handle sysfs well (it lists the files but cannot read
them), so I fall back to a podman jail, which shares the kernel and relies on namespaces. This is less
secure, but better than nothing and I am lazy. `[tool.pip-vm]` in pyproject.toml says so
(`compatible_jails = ["podman"]`), and pip-vm refuses to install hw-inv in a VM or without `--share /sys`.
The host's /sys is mounted read-only at /run/pipvm-shares/sys and found with pip-vm-hostpath.
