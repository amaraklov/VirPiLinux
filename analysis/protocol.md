# VPC configuration protocol

Reference for the configuration interface of VIRPIL VPC devices as used by these tools.
Applies to firmware 20260105 (R-VPC CDT-AeroMax) and 20260723 (L-VPC VMAX Prime Throttle,
R-VPC Panel #2), which share config layout `v1`. Items marked *(unconfirmed)* are not
fully understood; the tools don't rely on them.

## Transport

- USB Full Speed, VID `3344`, PID per device (`44C4` AeroMax, `8196` throttle, `425A` Panel #2).
  Interface 0 = joystick, interface 1 = config.
- Config interface: vendor usage page `0xFF00`, feature reports only (no output reports):

| Report ID | Payload | Used for |
|---|---|---|
| `0x02` | 36 B | Command channel: request with SET_FEATURE, answer with GET_FEATURE |
| `0x03` | 208 B | Live status, polled ~8 Hz with GET_FEATURE |
| `0x04` | 19 B | Not used by these tools |
| `0xFF` | 130 B | Calibration page requests (`0x52`) and writes (`0x57`); the answer comes back tagged report ID `0x01` |

On Linux this is `ioctl(HIDIOCSFEATURE/HIDIOCGFEATURE)` on the interface-1 `/dev/hidrawN`
(the node number changes when the device re-enumerates; find it by `HID_ID` + interface `1.1`).

## Report 0x02: command channel

Layout: `02 CMD ADDR_LO ADDR_HI LEN DATA[32]`

| CMD | Meaning | Notes |
|---|---|---|
| `0x01` | Read config memory | `ADDR` little-endian, `LEN` = 0x20 (or 0x10). Reply echoes the 5-byte header followed by `LEN` bytes. |
| `0x02` | Write config memory | Same layout as read, 32 data bytes. Allow ~155 ms between blocks (EEPROM write time). |
| `0x03`, `0x04` | Commit / finish save | Sent once each after the last write, as `03 c0 03 20` / `04 c0 03 20` + 32×`ff`. The device re-enumerates about 1 s later. |
| `0x0D` | Begin a transfer | `0d 00 00 01` before calibration-page transfers; `0d 00 00 00 01` before a save. No reply. On 20260723 a bare `0d` also makes the device stream every 32-byte block as report 0x02 replies, ending with `0e`. |
| `0x0E` | End a transfer | `0e 00 00 01` after a calibration-page transfer. *(unconfirmed whether other forms write anything: don't send it outside that pattern.)* |
| `0x65` | Enter save mode | `65 00 00 00 01`, sent first, ~0.5 s before the save. |

Read sequence:
1. `01 f0 03 10`: read 16 B info block at 0x3F0
2. `0d 00 00 01`, report `0xFF` `52 00`, `0e 00 00 01`, then `52 01` / `52 02`: calibration pages 0–2
3. `01 <addr> 20` for 0x000 … 0x340 in 0x20 steps
4. Poll report `0x03` for live values

Per-block `01` reads work on both firmware versions.

Save sequence:
1. `65 00 00 00 01`, wait ~0.5 s, then `0d 00 00 00 01`
2. `02 <addr> 20 <32 bytes>` for 0x000 … 0x3C0 (31 blocks, whole image, ~155 ms apart), each
   followed by a `01` read-back of the same block to verify it.
   Bytes 0x000–0x001 and 0x30C–0x30D are sent as `00 00` (see memory map).
3. Calibration pages 1 and 2 written with report `0xFF` `57 01 …` / `57 02 …`
4. `03 c0 03 20 ff…`, then `04 c0 03 20 ff…`; the device drops off USB and comes back
5. After reconnect, read everything back and compare.

If a save stops after step 3 without the commit, the device keeps the new data with
checksum `00 00` and device-managed bytes `00 00`, and still answers reads. Running a full
save again (e.g. `vpc-write --restore <backup> --yes`) completes it; the device then matches
the backup exactly, checksum included. Read the device before unplugging it.

The save may also zero LOW/HGH of no-centre axes in calibration page 1; keep that in mind
when diffing.

## Config memory map (1 KB, matches ATmega32U4 EEPROM size)

| Address | Contents |
|---|---|
| 0x000 | **Checksum (2 B), computed by the device** at commit (`03`/`04`): the host writes `00 00`, and a read-back during the save still shows `00 00`. Not a standard CRC-16 or sum over 0x002–end. Same content always gives the same checksum. Byte 0x002 = `41` *(unconfirmed: layout version)* |
| 0x01B–0x09A | **Button map**: physical button for logical button L at 0x01A+L (L = 1–128; 0 = unused). |
| 0x09B–0x11A | **Button mode/shift** for logical button L at 0x09A+L: low 5 bits = mode, bits 5–7 = shift. See Buttons below. |
| 0x11B–0x1B2 | **Axis records**, 8 × 19 bytes, see Axis records below. |
| 0x1FF | `01` |
| 0x200–0x22E | **Curve sets**, rows of 12 bytes: set N point M = byte 0x200 + 12·(N−1) + (M−1), percent (e.g. `32 3c 46 50 5a 64 …` = 50, 60, 70 … 100 %). |
| 0x22F | Copy of the POV modes byte 0x33F. |
| 0x230–0x25F | **Simple LED indication**, 16 slots in three 16-byte columns: button at 0x230+i, colour at 0x240+i, LED tag at 0x250+i. See LEDs below. |
| 0x260–0x261 | **S0 LED** (shown when no shift layer is active): LED tag, colour. |
| 0x262–0x291 | **ALPS hats**, 8 × 6 bytes: mode (`---`/4W/8W = 0/1/2), centre, up, right, down, left (physical buttons). *(`8W` code unconfirmed.)* |
| 0x292 | **Timers**: high nibble button delay, low nibble encoder delay (index into No Delay, 20 … 140 ms; `5` = 100 ms default). 0x293 = long-press timer index, 16 ms steps (`06` = 96 ms default). |
| 0x294–0x2AB | **Encoders**, 8 × 3 bytes: mode (`---`/EncoderDial/EncoderScroll = 0/1/2), A, B physical buttons. |
| 0x2AC–0x2C3 | **Toggle pairs**, 12 × 2 bytes: A, B physical buttons. |
| 0x2C4–0x2CF | **Hardware boards** (shift-register boards), 4 × 3 bytes: `1 << port`, board type id, `0x80 \| button bytes`. AeroMax `20 1d 8d` = port 5, grip 0x1d, 13 bytes; Panel #2 `20 10 86` = port 5, 6 bytes. Treated as read-only. |
| 0x30A | `40 0e`, then 0x30C–0x30D: **device-managed** (sent as `00 00`; the device restores its value at commit). 0x30E `41`, then VID / PID (LE) and the USB product name (e.g. `VPC CDT-AEROMAX`) |
| 0x331 | `02 "01234567"`: serial/ID string slot. |
| 0x33E | **Number of buttons the device reports over USB** (see SHIFT and POV). |
| 0x33F | **POV modes** (see SHIFT and POV). |
| 0x340–0x3EF | `ff` (unused) |
| 0x3F0 | Info block (16 B). |

Device identity lives in the config data; the controller board (`CNT-ATMEGA32U4`) is the
same on all devices listed above.

## Axis records (0x11B + 19·n, n = 0..7)

Record position n = slot P1…P8. Column names follow the profile XML (`AXES_TABLE`).

| Byte | Field | Encoding |
|---|---|---|
| +0 | Name | which HID axis the slot drives: 1–8 = X, Y, Z, rX, rY, rZ, Slider, Dial; 0 = unused (`---`) |
| +1 | Source | `04` VPC_Sens, `05` VPC_Stick |
| +2 | Port, Sub.Port | low nibble = port, high nibble = sub-port |
| +3 | Calibration | bit 6 (`40`) = With center, else No center |
| +4 | Inversion, Smooth | bit 7 = inverted; low bits n = smoothing x(n+1): `01` x2, `03` x4, `05` x6 |
| +5 | Curve type | `00` Disabled, `n` = Curve set #n |
| +9 | DZ LOW, DZ BEG | high nibble = LOW %, low nibble = BEG %, 0 = OFF |
| +10 | DZ HGH, DZ END | high nibble = HGH %, low nibble = END % |
| +11 | DZ DYN | value as-is (e.g. 0, 50, 200 = `c8`) |
| +13..+15 | Log.LOW, Log.HGH, Log.END | values as-is (50/50/100 centred, 0/0/100 not) |
| +6..+8, +12, +16..+18 | — | zero on every axis; meaning unknown |

*(Source/Port/Sub.Port and Calibration type are decoded but not write-tested.)*

Clearing a whole axis record does not remove the axis from the USB descriptor: the
descriptor declares one 16-bit slot per record position, but what drives axis presence is
not known. The invert bit takes effect immediately after the save (throttle P1 at idle:
0 → 60000).

## Calibration pages (report 0xFF / 0x01)

Request `ff 52 PAGE` (`0x52` = 'R'); write `ff 57 PAGE <data>` (`0x57` = 'W'). Reply begins
`01 04 05`.

- **Every page (0, 1, 2) ends in CRC-16/CCITT-FALSE over bytes 0–125, stored little-endian
  at 126–127.** The host computes it; the device doesn't.
- **Page 0**: hardware ID and runtime data. Not written by these tools.
- **Page 1**: 7 groups of 9 bytes, group i = slot Pi: Cal.BEG, Cal.LOW, Cal.HGH, Cal.END
  (u16 LE) + flag. Flag = Offset in 45° steps (2 = 90°, 3 = 135°, 4 = 180°, 5 = 225°).
  No group for P8. LOW = HGH = resting position for centred axes.
- **Page 2**: per-LED colours, one byte per LED at index Tag−1 (see LEDs). Bytes 100–125 are zero.

Calibration needs no special device mode: the host reads raw values from report 0x03, computes
BEG/LOW/HGH/END, and writes page 1. A page can be pushed live with `02 0d`, `ff 57 01 <page>`,
`02 0e`; the normal save makes it permanent. The config memory doesn't change.

## Report 0x03: live status (~8 Hz)

`03 0c 00 SS SS` + 7×u16 LE raw sensor values + …
- Bytes 3–4 count up steadily: uptime/ticks.
- Next 14 bytes: raw value i belongs to slot Pi (the same as calibration group i), not to the
  HID axis. These are the uncalibrated readings that calibration page 1 converts.
- The rest: *(unconfirmed)* `30 75`×5 = 30000 scale constants; `80`×6 = centred hat/axis states.

## Buttons

Profile `BUTTONS_TABLE` row L (Logic, Physical, Mode, Shift) ↔ config bytes 0x01A+L (physical)
and 0x09A+L (mode | shift<<5).

- **Mode**: 0 Normal, 1 Inverted, 2 Toggle, 3 Toggle on Release, 4 Toggle Pulse, 5 Toggle Pulse
  on Release, 6 Encoder, 7 Encoder(Buffer), 8 Click on Push, 9 Click on Release, 10 Click on Push &
  on Release, 11 Click after short press, 12 Click after long press, 13 Pulse, 14 Pulse Inverted,
  15 Long Press, 16 Long Press Inverted, 17 Long Press Pulse, 18 Long Press Pulse Inverted.
  *(Seen in use: 0, 1, 2, 4, 6, 18; the others are assumed to follow this order.)*
- **Shift** code = 0 for OFF, n+1 for SHFTn (byte values SHFT0 `20`, SHFT1 `40`, … SHFT5 `c0`).
- Factory AeroMax map: logical 1–24 = physical 1–24 (13–24 on SHFT1), 25–36 = physical 13–24 on
  SHFT2, 37–128 unused.

## SHIFT and POV

- **S1–S5** = indication slots 1–5; button = the physical shift button.
- **POV modes** (0x33F): 2 bits per POV, OFF/4B4W/4B8W/8B8W = 0–3 (an `AXIS()` mode exists; its
  code is unknown). E.g. `0d` = POV1 4B4W + POV2 8B8W. The same value is copied at 0x22F.
- **0x33E** = highest used logical button − buttons taken by POVs (4B4W and 4B8W take 4, 8B8W
  takes 8). E.g. 4B4W → `01`/32, 4B8W → `02`/32, 8B8W → `03`/28, 4B4W+4B4W → `05`/28,
  4B4W+8B8W → `0d`/24. `vpc-write` recomputes 0x33E and the 0x22F copy whenever `povN` or
  `bN.phys` changes; without that a newly mapped high button doesn't reach the PC.
- **A POV is built from the first logical rows of the button map**: POV1 = logical rows 1–4
  (U, R, D, L) for 4B4W/4B8W, or rows 1–8 for 8B8W; POV2 takes the next rows, and so on. The
  profile XML labels those rows `POV1 U`, `POV1 R`, … and numbers the remaining rows from
  `Button 1`. To turn a hat into a POV, map its four directions into rows 1–4, then set the POV.
  Turning POV1 on changes the USB descriptor at the next enumeration (Panel #2: 42 → 38 buttons
  + 1 hat; throttle: 70 → 66 + 1 hat).
- **Linux shows only one hat** with two POVs set, although the USB descriptor declares 2 hat
  switches: the kernel maps duplicate hat usages onto ABS_HAT0. Possible fix, untested: the HID
  quirk `HID_QUIRK_INCREMENT_USAGE_ON_DUPLICATE`.

## LEDs

- **Colour byte** `0bBBGGRR`, 2 bits per channel (levels 0–3); the same numbers as the profile
  XML `Data` values. 2 = medium red, 8 = medium green, 32 = medium blue, 40 = turquoise (G2 B2).
- **Per-LED colours are calibration page 2**, one byte per LED at index Tag−1. Tags: on-board
  (master) LEDs 1–20, add-on boards `srN` LED MM = 20·N + MM (sr1 = 21–40 … sr4 = 81–100). The
  AeroMax grip is sr1.
- **Simple indication** (0x230–0x25F, slots 1–16): colour byte bit 6 = ON, bit 7 = TGL, neither =
  OFF; low 6 bits = colour. Slots 1–5 are SHIFT S1–S5.
- Colours take effect through the normal save; there is no live LED command.

## Device notes

- **Panel #2** (3344:425a): 17 on-board LEDs, no add-on boards. Controls by logical button:
  1–22 = 11 momentary rockers (pairs, even = first direction), 23–26 = 4-way hat, 27/28 and 29/30
  = two maintained 2-position toggles, knobs: push 31/34/37, turns 32–33/35–36/38–39 (mode
  Encoder), 40 = push button, 41/42 = maintained 3-way switch (centre = no button).

## Profile XML mapping

`tools/vpcxml.py` converts a profile XML into a vpc-profile. Notes: the button table's row
position is the logical button (POV rows are labelled `POVn X`); `Linearity set` is taken as
curve set 4; profiles may write Cal.HGH/Log.HGH as 0 for centred axes, and the converter uses
LOW; calibration rows go up to P7; calibration is tied to a physical device only for files in a
`PROFILES/<hardware-id>/` folder. The `*_led_rgb_all` fields are not stored on the device.
Unsupported fields (axis-to-button `ab_*`, zoom/trim/throttle-detent `sf_*`, sleep, curve type)
are listed and left as they are. An incomplete profile (no button table) is refused.

## Linux notes

- **hidraw numbers can run out.** A Wine process (`winedevice.exe`) that has opened game
  controllers keeps every hidraw node it opened, even after the device has gone. Each save
  re-enumerates the device, so after many saves all 64 numbers can be taken and the device comes
  back with its config interface bound only as hiddev. The write tools refuse to start when fewer
  than 4 are free.
