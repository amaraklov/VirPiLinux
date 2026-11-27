# VirPiLinux: configure VIRPIL controllers from Linux

Native Linux command-line tools to read, configure and calibrate VIRPIL VPC
devices (joysticks, throttles, control panels) without Windows or the official
VPC Configuration Tool. Everything was worked out by watching the official tool's
own USB traffic. No firmware is touched; the tools only use the same
configuration commands the official tool sends.

| Tool | What it does | Writes to the device? |
|---|---|---|
| `vpc-dump` | Shows a device's whole configuration: axes, calibration, curves, buttons, shift layers, encoders, hats, POV, timers, LEDs | No |
| `vpc-write` | Changes settings (axes, curves, buttons, LEDs, shift, encoders, toggles, hats, POV, timers), or restores a saved config | Only with `--yes` |
| `vpc-profile` | Saves a device's settings as a readable JSON profile, shows differences, and loads profiles back | `import` only, with `--yes` |
| `vpc-calibrate` | Calibrates axes the same way the official tool does, or restores a saved calibration | Only with `--yes` |
| `vpc-selftest` | Decides whether a firmware these tools haven't seen can be written: checks, a test write, exact restore | Only with `--yes` (then restores) |
| `vpc-watch` | Live check of the raw axis values: which control moves which axis, and how far | No |
| `vpc-buttons` | Live check of buttons and hats: which control is which button number | No |
| `vpc-config` | Starts the official Windows tool under Wine, in the version that matches the device's firmware | (it's the official tool) |

## Tested devices

| Device | USB ID | Firmware | Read | Write | Calibrate |
|---|---|---|---|---|---|
| R-VPC CDT-AeroMax (stick) | 3344:44c4 | 20260105 | ✓ | ✓ tested | ✓ tested |
| L-VPC VMAX Prime Throttle | 3344:8196 | 20260723 | ✓ | ✓ tested | ✓ checked |
| R-VPC Panel #2 | 3344:425a | 20260723 | ✓ | ✓ tested | (no axes) |

All VIRPIL devices seen so far share one controller firmware (`CNT-ATMEGA32U4`),
with the same config layout across both firmware versions.

### Official profiles

`vpc-profile` also reads profile XMLs saved by the official VPC Configuration Tool
(any version):

```
vpc-profile diff   "VPC CDT-AEROMAX.XML" --pid 44c4    # compare with the device
vpc-profile import "VPC CDT-AEROMAX.XML" --pid 44c4    # dry run, then --yes
vpc-profile convert "VPC CDT-AEROMAX.XML" -o stick.json
```

Tested against every save captured from the official tool: applying the profile it
auto-saved reproduced its write byte for byte (12 of 12). Notes:

- Settings these tools don't support are listed and left as they are on the device:
  axis-to-button (`ab_*`), zoom, trim and throttle detents (`sf_*`), USB sleep.
- The XML says nothing about which physical device it came from, except that the
  tool auto-saves profiles to `…\AppData\Local\VIRPIL\PROFILES\<hardware-id>\`.
  Calibration from an XML is only imported from that folder, onto the matching
  device.
- An incomplete XML (the official tool can leave one behind when a save fails) is
  refused.

### Layout registry

The firmware decides where each setting lives in the device's settings memory. What
these tools track is that **layout**, not the firmware itself: both firmware versions
seen so far (20260105, 20260723) use the same layout, `v1`. Which firmware uses which
layout is data, not code, so a new firmware needs no new release of the tools:

- `tools/compat.json`: shipped records (firmware, product or any, layout, status, evidence).
- `~/.config/vpc-linux/compat.json`: records written by `vpc-selftest` on this machine.

Status, from strongest to weakest:

| Status | Meaning | Writes |
|---|---|---|
| **verified** | every decoded field matched an official-tool profile, and a captured official save was reproduced byte for byte | yes |
| **tested** | `vpc-selftest` passed on this device: structure checks, a test write whose effects the device reported over USB, and an exact restore | yes |
| **candidate** | no record, but every structure check agrees with layout v1 | no: run `vpc-selftest` |
| **incompatible** | no record and a structure check fails: the layout has probably moved | no |
| **failed** | `vpc-selftest` found a difference | no |

The tools never read or modify the firmware program itself, only the settings
memory and calibration pages, using the official tool's own commands. Firmware
files are never needed. See [New firmware](#new-firmware).

## Setup

- Python 3, standard library only. No packages to install.
- Read/write access to the device's `/dev/hidraw*` nodes. On most desktop
  distributions the logged-in user already has it for game controllers (a
  `uaccess` ACL). If `vpc-dump --list` finds nothing, add a udev rule such as
  `SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3344", TAG+="uaccess"`.
- Put the tools on your PATH, for example:
  ```
  for t in vpc-dump vpc-write vpc-profile vpc-calibrate vpc-selftest vpc-watch vpc-buttons vpc-config; do
      ln -sf "$PWD/tools/$t" ~/.local/bin/$t
  done
  ```

Devices are chosen by USB product ID with `--pid` (`vpc-dump --list` shows them).

## Safety model

Every tool that writes follows the same rules:

1. **Dry run by default.** Without `--yes` it prints the exact bytes that would
   change and stops.
2. **Backup first.** Before any write, the current config (1 KB) and the three
   calibration/LED pages are saved to `analysis/backups/<time>-<pid>-before-*.bin`
   and `…-cal.bin`.
3. **Verified write.** It uses the official tool's save sequence: enter save mode,
   write each 32-byte block and read it back, write the calibration/LED pages,
   then commit. A block that doesn't read back correctly aborts the save before
   the commit.
4. **Checked after reconnect.** The device restarts after a save. The tool waits
   for it, reads everything back, and reports any difference along with the
   command to restore the backup.
5. **Refusals.** It refuses when too few Linux hidraw numbers are free (see Known limitations), firmware that is not verified or tested, an unexpected layout, damaged
   backups, backups from a different device, and calibrations from axes that
   weren't moved far enough.

## Command reference

Every tool takes `--help` (full option list, with examples) and `--version`. Devices
are chosen with `--pid`, the USB product ID in hex (`vpc-dump --list` shows them).
Tools that write do a dry run unless given `--yes`.

| Tool | What it does | Writes? |
|---|---|---|
| `vpc-dump` | decode a device's settings, compatibility status and checks | never |
| `vpc-write` | change named settings, or restore a saved config image | with `--yes` |
| `vpc-profile` | export, diff, import and convert profiles (JSON or official XML) | `import --yes` |
| `vpc-calibrate` | calibrate axes from Linux, or restore a calibration backup | with `--yes` |
| `vpc-selftest` | test whether an unrecorded firmware can be written; list records | with `--yes` (restores) |
| `vpc-watch` | live axis view: travel against the calibration | never |
| `vpc-buttons` | live button and hat view, numbered as games see them | never |
| `vpc-config` | start a given official tool version under Wine | (the official tool) |

### vpc-dump

| Option | Meaning |
|---|---|
| `--list` | list connected VIRPIL devices and stop |
| `--pid PID` | device to read (default: the first found) |
| `--hex` | also hexdump the 1 KB config memory |
| `--save FILE.bin` | also save the config image to a file |
| `--report` | print a compatibility report (JSON: firmware, product, status, checks; no serial or hardware ID) and stop |

### vpc-write

| Option | Meaning |
|---|---|
| `--pid PID` | device (required) |
| `--set NAME=VALUE` | a setting to change; repeat for several in one write (names: see [vpc-write](#vpc-write)) |
| `--restore IMAGE.bin` | write a full saved config image back (e.g. a backup) |
| `--yes` | actually write |

### vpc-profile

| Command | Options | Meaning |
|---|---|---|
| `export` | `--pid PID` `-o FILE` `--with-calibration` | write the device settings to a JSON profile (stdout without `-o`) |
| `diff PROFILE` | `--pid PID` | named differences between a profile (JSON or official XML) and the device |
| `import PROFILE` | `--pid PID` `--with-calibration` `--any-device` `--yes` | apply a profile; dry run without `--yes` |
| `convert XML` | `-o FILE` | official-tool profile XML to vpc-profile JSON |

### vpc-calibrate

| Option | Default | Meaning |
|---|---|---|
| `--pid PID` | | device (required) |
| `--axes X,Y,...` | all used axes | axes to calibrate, by the names `vpc-dump` shows |
| `--start-delay S` | 3 | countdown before the MOVE phase |
| `--move-seconds S` | 25 | MOVE phase: push each axis to both stops |
| `--centre-seconds S` | 4 | CENTRE phase: let go (hold springless axes at their middle) |
| `--margin PCT` | 0.2 | pull the measured extremes inward by this % of travel |
| `--min-travel PCT` | 90 | keep an axis's old values unless it reached this % of the old range |
| `--force` | | apply even to axes that barely moved |
| `--apply FILE.json` | | write saved BEG/CENTRE/END values instead of measuring |
| `--restore-cal FILE-cal.bin` | | restore a calibration/LED page backup |
| `--yes` | | actually write |

### vpc-selftest

| Option | Meaning |
|---|---|
| (none) | status of every connected device and what to run; never writes |
| `--list` | show the compatibility records (shipped and this machine) |
| `--pid PID` | device to test; without `--yes`, shows the checks and test plan |
| `--yes` | run the test write, then restore |
| `--force` | test even if the firmware is already verified or tested |
| `--restore-last` | write back the device's newest pre-test backup (an interrupted test); dry run without `--yes` |

### vpc-watch and vpc-buttons

| Tool | Option | Default | Meaning |
|---|---|---|---|
| both | `--pid PID` | | device (required) |
| both | `--seconds S` | 10 / 30 | how long to watch |
| `vpc-watch` | `--start-delay S` | 5 | countdown before watching |

### vpc-config

`vpc-config VERSION` starts that version of the official tool from its Wine prefix
(`20260105`, `20260723`, or `latest`). See [The official tool under Wine](#the-official-tool-under-wine).

## vpc-dump

```
vpc-dump --list              # list connected VIRPIL devices
vpc-dump --pid 44c4          # full decoded configuration
vpc-dump --pid 44c4 --hex    # plus a hex dump of the config memory
vpc-dump --pid 44c4 --save img.bin
```

Shows identity, axis settings and calibration (with the physical control names
where known), curves, every button with its physical button, mode, shift layer and
control name, shift layers S0–S5, encoders, toggle pairs, ALPS hats, POV, timers,
hardware boards, LED colours and LED indication rules.

## vpc-write

```
vpc-write --pid 44c4 --set X.dz=3                       # dry run: show the change
vpc-write --pid 44c4 --set X.dz=3 --yes                 # write it
vpc-write --pid 44c4 --restore analysis/backups/<file>.bin --yes
```

Several `--set` options can be combined in one write. `vpc-write --help` lists
every setting. In short:

| Area | Settings |
|---|---|
| Axes (`X Y Z rX rY rZ Slider Dial`) | `AXIS.invert=0\|1`, `.smooth=x2\|x4\|x6`, `.curve=0-4`, `.dz-beg/.dz-low/.dz-hgh/.dz-end=0-15` (%), `.dz=0-15` (centre deadzone), `.dz-dyn=0-255` |
| Curves | `curveN.pM=0-100`: curve set 1–4, point 1–11 |
| Buttons (logical 1–128) | `bN.phys=0-128`, `bN.mode=Normal\|Inverted\|Toggle\|…` (the tool's 19 modes), `bN.shift=off\|0-5` |
| Shift layers | `shiftN.button/.type/.colour/.led` (S1–S5), `shift0.led/.colour` (LED when no shift is active) |
| Encoders (1–8) | `encN.mode=off\|EncoderDial\|EncoderScroll`, `encN.a`, `encN.b` (physical buttons) |
| Toggle pairs (1–12) | `tglN.a`, `tglN.b` (physical buttons) |
| ALPS hats (1–8) | `hatN.mode=off\|4W\|8W`, `hatN.center/.up/.right/.down/.left` |
| POV (1–4) | `povN=OFF\|4B4W\|4B8W\|8B8W` |
| Timers | `timer.button`, `timer.encoder` = 0/20/40/…/140 ms; `timer.long` = 0–224 ms in 16 ms steps |
| LEDs | `GROUP.ledN=COLOUR`, `GROUP.all=COLOUR` (GROUP = `master` on-board, `sr1`–`sr4` add-on boards; the AeroMax grip is `sr1`) |
| LED indication (slots 1–16) | `indN.type=off\|on\|tgl`, `.button`, `.colour`, `.led` |

**Colours** are a name (`off red green blue yellow cyan turquoise magenta white
orange purple`), a palette number 0–63 (the same numbers as in the official
tool's profile XML), or `R,G,B` levels 0–3. The levels match the
OFF/30%/60%/100% boxes in the official colour picker.

**Things vpc-write handles for you:** when a button mapping or POV changes, it
also updates the button count the device reports to the PC, and a second copy of
the POV setting, the same way the official tool does. Without that, a newly
mapped high button wouldn't reach games.

**Mind your game bindings:** a POV is built from the **first rows of the button
map** (POV1 = logical buttons 1–4, or 1–8 for 8B8W; POV2 the next ones). Turning one
on turns those buttons into a hat, and **every higher button number moves down**
(by 4 for 4B4W/4B8W, 8 for 8B8W). To make a physical hat a POV, map its four
directions into rows 1–4 first. Remapping buttons changes what games see in the same way. LED, deadzone,
curve and calibration changes don't affect bindings.

## vpc-profile

```
vpc-profile export --pid 44c4 -o stick.json                     # save settings
vpc-profile export --pid 44c4 -o stick.json --with-calibration  # ...including calibration
vpc-profile diff stick.json --pid 44c4                          # what differs, by name
vpc-profile import stick.json --pid 44c4                        # dry run
vpc-profile import stick.json --pid 44c4 --yes                  # write (backup + verify)
```

A profile is JSON with named settings, so it's readable and easy to edit: axes
(deadzones, curve, smoothing, inversion), curves, the full button map, shift
layers, LED indication, encoders, toggles, ALPS hats, POV, timers and every LED
colour. Uses:

- **Per-game setups:** keep one profile per game and switch with one command.
- **Undo anything:** importing a profile you saved earlier puts every covered
  setting back. Tested offline: applying the AeroMax profile to the images from
  the LED and POV tests gave the original settings byte for byte.
- **Edit by hand:** change a value in the JSON, run `diff` to check, then `import`.

Import is written through the same code as `vpc-write`, with these extra rules:

- The profile must be for the same product (USB PID), unless `--any-device`.
- Every axis must be wired the same way on the device (axis number, sensor, port).
  Wiring is never written, so a throttle profile can't be pushed onto a stick.
- Calibration is only imported with `--with-calibration`, and only onto the same
  physical device it came from (hardware ID check).
- The import sets every slot it covers: buttons that aren't in the profile become
  unused. The `info` section (USB button count, hardware boards) is never imported;
  the button count is recomputed.

## vpc-calibrate

```
vpc-calibrate --pid 44c4                         # all axes, dry run
vpc-calibrate --pid 44c4 --axes X,Y --yes        # just the main stick, write
vpc-calibrate --pid 44c4 --restore-cal analysis/backups/<file>-cal.bin --yes
```

Two timed phases, no keypresses: **MOVE** (default 25 s), where you push every
selected axis to both stops several times, then **CENTRE** (4 s), where you let
go. Axis names are the ones `vpc-dump` shows for that device (on the VMAX
throttle, for example, the left lever is `rX`). Safety checks:

- An axis is only updated if its travel reaches 90% of the old calibration on
  each side of centre (`--min-travel`; `--force` overrides).
- Sliders and dials that are calibrated "with centre" have no spring. Hold them
  at their middle by hand during the CENTRE phase.
- `--apply FILE.json` writes previously measured values instead of measuring.

### Example: recalibrating after drift

Hall sensors can drift over time: an axis no longer reaches full output at its stop,
reaches it before the stop, or doesn't rest at centre. This example recalibrates
the CDT-AeroMax main stick (`X`, `Y`). The numbers are illustrative.

**1. Check whether it has drifted.** Watch the axes while you push the stick into
every corner and around the edge a few times:

```
vpc-watch --pid 44c4 --seconds 20
```
```
slot name    control           min    max travel  % of calibrated
P1   X       stick X         40890  46420   5530              81%
P2   Y       stick Y          8402  15066   6664              99%
```

- **About 100%:** fine.
- **Well below 100%** (X above): the axis can't reach full output any more.
- **Well above 100%:** it reaches full output before the stop, so the last part of
  travel does nothing.

Also compare `min`/`max` with `Cal.BEG`/`Cal.END` in `vpc-dump --pid 44c4`. A
range that has shifted to one side shows up there even when the travel is still
about 100%. If the stick doesn't rest at centre in a game, the centre has drifted;
recalibrating fixes that too.

**2. Measure (dry run).** Calibrate one control at a time, so you only have to
think about one thing while moving it:

```
vpc-calibrate --pid 44c4 --axes X,Y
```

During **MOVE** (25 s), push the stick to every stop several times: full left,
right, forward and back, and around the edge. During **CENTRE** (4 s), let go and
don't touch it. Nothing is written; it prints old and new values:

```
axis     type        old BEG   LOW   END     new BEG   LOW   END
X        centred       40278 43641 47074     40902 43650 46405  SKIPPED (low side 82% of old calibration)
Y        centred        8392 11656 15082      8410 11660 15060
```

`SKIPPED` means the new range is much smaller than the old one, below the 90%
safety limit. That's either a missed stop during MOVE (run it again and push
further) or real drift (step 3).

**3. Write it.** Running with `--yes` measures again, then backs up the current
calibration and writes the new one:

```
vpc-calibrate --pid 44c4 --axes X,Y --yes
```

If the axis really has drifted and keeps showing `SKIPPED` even though you're
hitting the stops, lower the limit for this run: `--min-travel 75`. `--force`
skips the check entirely. Use it only when you're sure you reached every stop.

**4. Check.** Run `vpc-watch --pid 44c4 --seconds 20` again: each recalibrated axis
should now read about 100%.

**5. Undo if needed.** Every write saves the previous calibration first
(`analysis/backups/<time>-44c4-before-calibrate-cal.bin`). To put it back:

```
vpc-calibrate --pid 44c4 --restore-cal analysis/backups/<time>-44c4-before-calibrate-cal.bin --yes
```

Other controls work the same way. Name them with `--axes`, using the names
`vpc-dump` shows:

- **Throttle levers** (VMAX: `--axes rX,rY`) have no centre. During MOVE, take
  them from idle to full several times; CENTRE doesn't matter.
- **Sliders and dials calibrated "with centre"** have no spring. During CENTRE,
  hold them at their middle by hand.
- **Leave the calibration to the device.** If you ever calibrated the joystick
  in Linux (`jscal`, or a desktop's game controller settings), reset that
  calibration so the two don't stack.

## vpc-selftest

```
vpc-selftest                      # status of every connected device (read-only)
vpc-selftest --list               # known firmware: shipped and tested on this machine
vpc-selftest --pid 44c4           # checks + test plan (dry run)
vpc-selftest --pid 44c4 --yes     # test write, then restore
```

For a firmware with no record. It refuses if any structure check fails. Otherwise it
makes one test save whose effects the device reports over USB, checks them, and
restores the original settings byte for byte. A pass records the firmware as
**tested** for that product, and the write tools accept it. Details in
[New firmware](#new-firmware).

## vpc-watch and vpc-buttons

```
vpc-watch --pid 8196 --seconds 20      # move controls; shows min/max/travel per axis
vpc-buttons --pid 425a --seconds 60    # press controls; prints button numbers and hat moves
```

`vpc-watch` reports how much of each axis's calibrated range you reached. 100% or
a little more means full output; a side well short of 100% means it needs
calibrating. `vpc-buttons` reads the Linux joystick device, so it shows button
numbers exactly as games see them. On a device with shift layers, the numbers
depend on which layer is active.

## The official tool under Wine

The official tool works under Wine as long as each device is opened with the tool
version that matches its firmware. The current tool refuses older firmware.

```
vpc-config 20260105    # CDT-AeroMax stick
vpc-config 20260723    # VMAX Prime Throttle, Panel #2
vpc-config latest      # newest tool; only works with devices on its firmware
```
Without an argument it prints this usage and starts nothing.

Each version is installed in its own Wine prefix (`~/.wine-virpil-<version>`,
with the registry key `HKLM\System\CurrentControlSet\Services\winebus` set to
`DisableHidraw=0` and `Enable SDL=0` so it talks to the hidraw devices directly).

Known Wine quirks:
- After a save the device restarts, and the tool keeps talking to the old,
  vanished device node: it "loses" the device. Close and reopen the tool.
- The 20260723 tool once raised an error (`line:0`) halfway through a save,
  before sending the commit. The device keeps working but holds an unfinished
  save. **Don't unplug it.** Check it with `vpc-dump`, then either finish the
  save or put the old settings back with
  `vpc-write --pid <pid> --restore <backup>.bin --yes`.

## Known limitations

- **POV hats on Linux:** in testing, POV1 showed no hat movement because buttons 1–4
  (the rows a POV is built from) weren't a hat's directions. With two or more POVs, Linux shows only the first hat (the kernel puts duplicate hat
  switches on the same axis). Binding hat directions as buttons works fine.
- Not decoded: the `AXIS()` POV mode and the SHIFT panel's `joy_mode` fields.
- The hardware board setup (which add-on boards are on which port) is shown
  but deliberately not writable: a wrong value could stop a device reading its
  own buttons.
- The ALPS hat layout was matched against the throttle's profile and not
  captured from a save; the `8W` hat mode code is inferred.
- Firmware updates aren't supported. Use the official tool if you need one.
- Not supported yet (left as they are on the device): axis-to-button, zoom, trim and
  throttle detent, and USB sleep settings.
- `vpc-selftest` has been run live on the Panel #2 (pass, restored byte for byte); the
  axis tests have only run against simulated devices so far.
- **Wine holds hidraw numbers:** Linux has 64 hidraw numbers, and Wine's
  `winedevice.exe` (any Wine app that sees game controllers, e.g. a game launcher)
  keeps every node it opened, even after the device restarts. Each save restarts the
  device, so after many saves a device can come back without its config interface.
  The write tools check first and refuse when fewer than 4 numbers are free, naming
  the program. Fix: quit the Wine app fully (a launcher in the tray still counts, or
  run `wineserver -k` in its prefix), then replug the device. `vpc-dump --list` warns
  about it; `vpc-selftest --pid <pid> --restore-last --yes` undoes an interrupted test.

## New firmware

When VIRPIL releases a firmware, update the device with the official updater as usual,
then:

1. `vpc-dump --pid <pid>` shows the status. Usually it is **candidate**: there's no
   record yet, but every structure check agrees with layout v1. The checks cover the
   stored USB identity, page CRCs, the USB descriptor (buttons, axes, hats), and every
   setting holding a value it can hold (axis records, curves, buttons, LED indication,
   encoders, toggles, hats, timers, POV copy, button count, LED colours, calibration).
   On 46 known-good images (all official-tool captures, before and after each save,
   and all backups) every check passes. On 330 simulated layout shifts (settings moved
   by 1 to 32 bytes, three devices) at least one check fails every time.
2. `vpc-selftest --pid <pid>` shows the test plan; `--yes` runs it (close games
   first). It saves a backup and makes one save with changes the device reports over
   USB on its own, so no buttons need pressing:
   - the first POV that is OFF is set to 4B4W: the joystick must gain a hat and lose 4
     buttons;
   - the highest axis record is cleared: the joystick must lose an axis;
   - if an axis rests at one end (throttle at idle, brake lever), it is inverted and must
     read at the other end.

   Then it writes the original config and calibration/LED pages back, and checks they
   match byte for byte and that the USB descriptor is back as before. A pass records
   **tested** for that firmware and product in `~/.config/vpc-linux/compat.json`, and
   the write tools accept the device.
3. `vpc-dump --pid <pid> --report` prints a JSON report (firmware, product, status,
   checks; no serial or hardware ID). Contributed reports become shipped records in
   `tools/compat.json`.

`vpc-selftest --list` shows all records. A person is only needed when the checks
fail (**incompatible**) or the self-test fails, meaning the layout really moved. Then:

1. Save a profile from the official tool and check it read-only:
   `tools/check_profile.py PROFILE.XML --pid <pid>` (axes) and
   `tools/check_profile_more.py PROFILE.XML --pid <pid>` (buttons, LEDs, indication).
2. Capture one save with the logging shim: `tools/capture-hid.sh <version> <label>`
   runs the official tool with `tools/hidlog/hidlog.so` preloaded and logs every HID
   feature report to `analysis/capture/`. `tools/hidview.py LOG` pretty-prints a log.
3. If the layout moved, it needs a new layout entry and decoder offsets in
   `tools/vpclib.py`. If both match v1 after all, add a `verified` record to
   `tools/compat.json`.

## Releases

Releases are git tags `v<version>`, listed in [CHANGELOG.md](CHANGELOG.md);
pre-releases end in `-beta.N`. `vpc-dump --version` (any `vpc-*` tool) shows the
version you have. To make a release: update `VERSION` in `tools/vpclib.py` and add a
CHANGELOG entry, commit, then `git tag -a v<version> -m "v<version>"` and
`git push origin main --tags`, and publish the tag as a GitHub release (tick
"pre-release" for betas). Support for a new firmware that keeps layout v1 needs only a
record in `tools/compat.json`, not a release.

## Files

```
tools/vpclib.py            shared library: device access, save sequence, decoders, layout registry, checks
tools/compat.json          firmware -> layout records (shipped)
CHANGELOG.md               releases
tools/vpcsettings.py       named settings, the shared write path, profile export/import
tools/vpcxml.py            official-tool profile XML -> vpc-profile conversion
tools/vpc-*                the command-line tools above
tools/check_profile*.py    compare a device with an official-tool profile XML (read-only)
tools/capture-hid.sh       run the official tool with HID logging
tools/hidlog/              LD_PRELOAD shim that logs HID feature reports
                           (build: gcc -shared -fPIC -O2 -o tools/hidlog/hidlog.so tools/hidlog/hidlog.c -ldl)
tools/hidview.py           pretty-print a capture
tools/extract_eeprom.py    rebuild a config image from a capture
tools/profile_fields.py    flatten / diff profile XMLs
analysis/protocol.md       protocol and memory-map notes
analysis/profiles/         profiles saved by the official tool, and *-current.json vpc-profile exports
analysis/capture/          HID captures
analysis/backups/          automatic backups made before every write
```
