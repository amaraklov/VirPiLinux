# Changelog

## v0.1.0-beta.2 (2026-11-29)

- `vpc-selftest`: removed the "clear an axis record" test. On the VMAX throttle the
  joystick still declared the axis afterwards, so the test failed on a good firmware.
  The axis records are now tested by the invert test, which passed live on the
  throttle (P1 at idle read 0, then 60000 inverted).
- `vpc-selftest` passed live on the VMAX throttle; both devices tested so far were
  restored byte for byte.
- README: example of recalibrating an axis after drift.
- README: section on VIRPIL and this project; section on recording a save and
  recovering from one.
- Removed `vpc-config` and the `capture-hid.sh` / `capture-vpc.sh` scripts.
- `analysis/protocol.md` rewritten as a format reference.

Versions follow [semantic versioning](https://semver.org). Each release is a git tag
`v<version>` (pre-releases: `-beta.N`); the version is also in `tools/vpclib.py`
(`VERSION`), shown by `vpc-<tool> --version`, and included in `vpc-dump --report`.
New firmware support normally needs no release: it is a record in `tools/compat.json`
(see README, "New firmware").

## v0.1.0-beta.1 (2026-11-27)

First public beta. Command-line tools only.

Tested on: VPC CDT-AeroMax stick (firmware 20260105), VPC VMAX Prime Throttle and
VPC Panel #2 (firmware 20260723), Linux 7.3.

- `vpc-dump`: read-only decode of the settings memory (axes, deadzones, curves, button
  map, shift, POV, encoders, toggles, hats, timers, LED colours and indication,
  calibration), compatibility status, checks, `--report`.
- `vpc-write`: change named settings; restore a saved image. Dry run by default, backup,
  verified write (each block read back before the commit), check after reconnect.
- `vpc-profile`: export/diff/import JSON profiles; read and import profile XMLs saved
  by the VPC Configuration Tool.
- `vpc-calibrate`: calibrate axes from Linux; restore calibration pages.
- `vpc-selftest`: decide whether a firmware these tools haven't seen can be written:
  structure checks, a test write the device reports over USB, exact restore.
- Firmware compatibility is data (`tools/compat.json` + a per-machine file), not code.
- `vpc-watch`, `vpc-buttons`: live axis and button views.
- HID logging and recovery tools (`hidlog/`, `hidview.py`, `extract_eeprom.py`) and
  protocol notes (`analysis/protocol.md`).

Known limitations: axis-to-button, zoom/trim/throttle detent, POV axis mode and USB
sleep settings are not supported (left as they are on the device); firmware updates
are done with VIRPIL's own updater. `vpc-selftest` has passed live on the Panel #2; its
axis tests have run against simulated devices only. Wine apps that see game
controllers leak Linux hidraw numbers when devices restart; writes now refuse when
too few are free (README, Known limitations).
