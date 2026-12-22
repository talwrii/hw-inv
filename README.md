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

## Alternatives and prior working

Nothing treats a USB serial, MAC, IMEI and so on as identifiers
of one physical device and recognises it wherever it is plugged in, which is why this exists.

- **osquery + Fleet**: the strongest existing option. The `usb_devices` table has vendor, model, serial and bus
  address across many machines, but it is a heavy stack, and the bus address is not a physical port.
- **GLPI + GLPI Agent**, **OCS Inventory**: per-machine snapshots of attached USB devices with VID:PID:serial.
  Enterprise-heavy.
- **usbexplorer** (frebergguru): SQLite log of connects and disconnects with VID:PID:serial; one host, very young.
- **usbrip**: rebuilds USB history from syslog, filters by VID/PID/serial/port. Archived since 2022.
- **USBGuard**: allow/block policy whose rule file is effectively a list of known devices (VID:PID, serial, port).
- **nixusb**: a declared device inventory turned into udev rules for stable names. NixOS-only.
- **hw-probe / linux-hardware.org**: public hardware-compatibility database, not your own inventory; anonymises serials.
- **Homebox**, **Snipe-IT**, **NetBox**, **RackPeek**: home/IT/network inventories with no notion of USB; you
  would add the identifiers as custom fields by hand.
- **Lansweeper**, **Open-AudIT**, **NetAlertX**: network scanners that record MACs; Lansweeper also sees USB IDs
  but is commercial and Windows-oriented.
- **Just notes (Obsidian, or any markdown)**: write a note per device with its serial and MAC, maybe having an LLM
  summarise what is plugged in. The quickest way to record things, but a note only knows what you typed: it cannot
  read identifiers off a device or tell you which device is plugged in, and such notes tend to go stale.
