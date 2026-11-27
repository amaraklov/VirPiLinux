# VPC configuration protocol (R-VPC CDT-AeroMax, firmware VPC-JOY-20260105)

Decoded from captures of the official VPC Configuration Tool 20260105 running under Wine,
recorded with `tools/capture-hid.sh` (LD_PRELOAD shim `tools/hidlog`). Status: **read and save
paths captured** (one deadzone change). Everything here is from observation; items marked
*(guess)* still need confirming with a targeted capture.

## Transport

- USB Full Speed, VID `3344`, PID `44C4`. Interface 0 = joystick, interface 1 = config.
- Config interface: vendor usage page `0xFF00`, feature reports only (no output reports):

| Report ID | Payload | Used for |
|---|---|---|
| `0x02` | 36 B | Command channel: request with SET_FEATURE, answer with GET_FEATURE |
| `0x03` | 208 B | Live status, polled ~8 Hz with GET_FEATURE |
| `0x04` | 19 B | Not used during load |
| `0xFF` | 130 B | Calibration block requests (`0x52`); the answer comes back tagged report ID `0x01` |

On Linux this is `ioctl(HIDIOCSFEATURE/HIDIOCGFEATURE)` on the interface-1 `/dev/hidrawN`
(the node number changes when the device re-enumerates; find it by `HID_ID` + interface `1.1`).

## Report 0x02: command channel

Layout: `02 CMD ADDR_LO ADDR_HI LEN DATA[32]`

| CMD | Meaning | Notes |
|---|---|---|
| `0x01` | Read config memory | `ADDR` little-endian, `LEN` = 0x20 (or 0x10). Reply echoes the 5-byte header followed by `LEN` bytes. |
| `0x02` | Write config memory | Same layout as read, 32 data bytes. The tool waits ~155 ms between blocks (EEPROM write time). |
| `0x03`, `0x04` | *(guess)* commit / finish save | Sent once each after the last write, as `03 c0 03 20` / `04 c0 03 20` + 32×`ff`. The stick re-enumerates about 1 s later. |
| `0x0D` | *(guess)* begin/select session | Sent before each read pass (`0d 00 00 01`) and before a save (`0d 00 00 00 01`). No reply read. |
| `0x0E` | *(guess)* end of pass | Seen as `0e 00 00 01`, and as `0e 40 03 20` + 32×`ff` after reading block 0x340. Not part of the save. **Still unknown whether it writes; don't send it.** |
| `0x65` | *(guess)* enter save mode | `65 00 00 00 01`, sent first, ~0.5 s before the save. |

Load sequence (same on device select and on LOAD VPC DEVICE):
1. `01 f0 03 10`: read 16 B info block at 0x3F0
2. `0d 00 00 01`, then report `0xFF` `52 00`: calibration page 0
3. `0e 00 00 01`, `0xFF` `52 01` / `52 02`: calibration pages 1–2
4. `0d`, then `01 <addr> 20` for 0x000 … 0x340 in 0x20 steps (27 blocks)
5. `0e 40 03 20 ff…`, then calibration pages 0–2 again
6. Then poll report `0x03` continuously

Save sequence (SAVE VPC DEVICE):
1. `65 00 00 00 01`, wait ~0.5 s, then `0d 00 00 00 01`
2. `02 <addr> 20 <32 bytes>` for 0x000 … 0x3C0 (31 blocks, whole image, ~155 ms apart), each
   followed by a `01` read-back of the same block to verify it.
   Bytes 0x000–0x001 and 0x30C–0x30D are sent as `00 00` (see memory map).
3. Calibration pages 1 and 2 written back with report `0xFF` `57 01 …` / `57 02 …`
4. `03 c0 03 20 ff…`, then `04 c0 03 20 ff…`; the stick drops off USB and comes back
5. After reconnect the tool re-reads everything, and also sends `ff 57 00 …` (page 0) once.
   A later read of page 0 still showed the old contents, so page 0 may be RAM-only or rejected.
   Its contents differ between saves (`…16 00 16 00 37` vs `…16 00 20 00 18`), so it looks like runtime data.

Side effect seen: the calibration page 1 the tool wrote back had the centre values of axes 6 and 7
set to 0 (`62 07 62 07` and `75 40 75 40` → zeros). These look like axes without a centre, so this
is probably the tool tidying unused fields, not damage. Keep it in mind when diffing.

## Config memory map (1 KB, matches ATmega32U4 EEPROM size)

Baseline image: `analysis/aeromax-config-baseline.bin`. Field meanings below are first reads.

| Address | Contents |
|---|---|
| 0x000 | **Checksum (2 B), computed by the stick.** The tool writes `00 00`; the stick stores its own value (`24 0e` → `61 96` after the deadzone change). Not a standard CRC-16 or sum over 0x002–end. It's computed at commit (`03`/`04`): a read-back during the save still shows `00 00`. Byte 0x002 = `41` *(guess: layout version)* |
| 0x01B–0x09A | **Button map**: physical button for logical button L at 0x01A+L (L = 1–128; 0 = unused). Confirmed by capture. |
| 0x09B–0x11A | **Button mode/shift** for logical button L at 0x09A+L: low 5 bits = mode, bits 5–7 = shift. See Buttons below. |
| 0x11B–0x1B2 | **Axis records**, 8 × 19 bytes, see the table below. |
| (old guess) 0x11B–0x1AF | Per-axis records ~13 B each (`01 04 05 40 81 …`, `02 04 03 40 01 …`, … up to `08 04 04 …`): axis number, source, flags, deadzone/saturation (`22 22`, `aa aa`, `32 32 64`) *(guess)* |
| 0x1FF | `01` |
| 0x200 | **Curve set #1, point 1** (profile field `CURVES/grp_crv_1/crv_eq_a_01`), percent: `32` = 50 → `58` = 88, confirmed. Earlier notes called this the X curve; that was wrong. X has Curve type Disabled, and set #1 is used by rX and rY. |
| 0x200–0x22F | Curve tables, rows of 12 bytes ending in `00`: X row `32 3c 46 50 5a 64 64 64 64 64 64 00` (centre 50, then 60 … 100 %), other rows all `64` (100 %). Which row is which axis, and what each point position means, isn't confirmed beyond 0x200. |
| 0x230–0x25F | **Simple LED indication**, 16 slots in three 16-byte columns: button at 0x230+i, colour at 0x240+i (bit 6 = ON, low 6 bits = colour), LED tag at 0x250+i. See LEDs below. |
| 0x262–0x291 | **ALPS hats**, 8 × 6 bytes: mode (`---`/4W/8W = 0/1/2), centre, up, right, down, left (physical buttons). Matched to the throttle profile. |
| 0x292 | **Timers**: high nibble button delay, low nibble encoder delay (index into No Delay, 20 … 140 ms; `5` = 100 ms default). 0x293 = long-press timer index, 16 ms steps (`06` = 96 ms default). |
| 0x294–0x2AB | **Encoders**, 8 × 3 bytes: mode (`---`/EncoderDial/EncoderScroll = 0/1/2), A, B physical buttons. |
| 0x2AC–0x2C3 | **Toggle pairs**, 12 × 2 bytes: A, B physical buttons. |
| 0x2C4 | `20 1d 8d 00 00 80 00 00 80 00 00 80` |
| 0x30A | `40 0e`, then 0x30C–0x30D `3e 10`: **device-managed** (sent as `00 00`; the device restores `3e 10` at commit). 0x30E `41`, VID at 0x30F (`44 33`), PID at 0x311 (`c4 44`), product name from 0x313 then VID `44 33` / PID `c4 44` (LE), then USB product name `VPC CDT-AEROMAX` |
| 0x331 | `02 "01234567"`: serial/ID string slot. 0x33E = USB button count, 0x33F = POV modes (see SHIFT and POV). |
| 0x340–0x3EF | `ff` (unused) |
| 0x3F0 | Info block: `ff ff 00 00 00 bd 18 ff 00 02 33 ff 15 ff 0c` |

## Report 0xFF / 0x01: calibration pages

Request `ff 52 PAGE` (`0x52` = 'R'). Reply begins `01 04 05`.
- Page 0: `01 00 7b 00 19 00 0b 00 19 00 0e 00 35 00 16 00`, then `4a 29`×20, then `01 02 03 …`
- Page 1: groups of 16-bit LE values per axis, e.g. `9d51 aa72 aa72 b7f1 | 00 | c200 9320 2d93 3ada | 02 | …`.
  Each group looks like min / centre / centre / max for one axis; the centre values
  match the live raw readings in report 0x03.
- Page 2: almost all zero, `20 20` at offset ~20.

## Report 0x03: live status (~8 Hz)

`03 0c 00 SS SS` + 7×u16 LE raw sensor values + …
- Bytes 3–4 count up steadily (`08 37` → `09 03` over 8 s): uptime/ticks.
- Next 14 bytes: raw axis values `aa72 2d8c 0e7c 07fc 0830 0760 3269`, jittering by a few counts.
  These are the uncalibrated sensor readings the calibration page converts.
- `30 75`×5 = 30000: *(guess)* scale constants; `1a a9 60 ea`; `80`×6 = centred hat/axis states.

## Same layout on other devices / firmware 20260723 (2026-11-27)

Read-only check of the VMAX Prime Throttle (3344:8196) and Panel #2 (3344:425a), both firmware 20260723, against profiles saved by the 20260723 tool (`analysis/profiles/throttle.xml`, `panel.xml`; `tools/check_profile.py` + `tools/check_profile_more.py`): every decoded address matched. Axes 163/163 on the throttle, buttons/LEDs/indication 420/420 (throttle) and 364/364 (panel). Firmware for both versions is the same board build, `CNT-ATMEGA32U4`; device identity lives in config data. Corrections the throttle forced:

- Axis record **position** = profile `Num` (P1…P8); record byte +0 = which HID axis it drives (`Name`, 0 = unused → profile shows `---`). On the AeroMax the two coincide. Calibration group i follows record i.
- Calibration flag = **Offset in 45° steps** (2 = 90°, 3 = 135°, 4 = 180°, 5 = 225°).
- Smoothing code n = x(n+1): `01` x2, `03` x4, `05` x6.
- Indication type: bit 6 = ON, **bit 7 = TGL**, neither = OFF.
- The 20260723 tool writes Cal.HGH/Log.HGH as 0 for centred axes in the profile, while the device stores HGH = LOW. *(Assumed to be the newer tool's profile convention; not confirmed.)*
- Panel uses button mode 6 (Encoder) on its rotary encoders.

**Save on 20260723 captured** (`*-save-throttle.hidlog`, throttle rX DZ BEG 2 → 4 %): identical sequence to 20260105 (`65`, `0d 00 00 00 01`, block writes 0x000–0x3C0 each read back ~0.12 s later, 0x30C–0x30D sent as `00 00`, `ff 57 01`, `ff 57 02`, `03`/`04 c0 03 20` commit). Only 0x124 and the device checksum changed. Reversed with `vpc-write --pid 8196 --set rX.dz-beg=2 --yes`: throttle identical to its pre-test backup, checksum back to `16 09`. vpc-write now allows 20260723.

The 20260723 tool *reads* differently: a bare `0d` makes the device stream every 32-byte block as report 0x02 replies, ending with `0e`. Our per-block `01` reads also work on 20260723. **Raw status order on the throttle checked** (vpc-watch, 2026-11-27): report 0x03 raw value i belongs to axis record/slot i (position), the same as calibration group i, not to the HID axis. Slots P1, P2, P4, P5 each swept exactly their own calibrated range; P3, P6, P7 weren't moved but rest inside their own ranges. vpc-calibrate and vpc-watch now name slots by the HID axis they drive (record byte +0), and vpc-calibrate allows 20260723.

## Official profile XML import (2026-11-27)

`tools/vpcxml.py` converts a profile XML from the official tool into a vpc-profile, and `vpc-profile diff/import/convert` accept it. Test: each of the 13 captured official saves was paired with the profile the tool auto-saved at that moment; applying the converted XML to the state before the save (rebuilt from the tool's own reads in the capture) reproduced the written config, LED page and calibration page byte for byte for all 12 complete profiles, on both firmware versions (stick and throttle, including all POV saves). The 13th, auto-saved during the failed panel save, is only 1.8 KB with no button table and is refused as incomplete.

Mapping notes: the button table's row position is the logical button (POV rows are labelled `POVn X`); `Linearity set` is taken as curve set 4 (not seen in use); the 20260723 tool writes Cal.HGH/Log.HGH as 0 for centred axes and the converter uses LOW; calibration rows only go up to P7; calibration is tied to a physical device only for files in the tool's `PROFILES/<hardware-id>/` folder. Unsupported fields (axis-to-button `ab_*`, zoom/trim/throttle-detent `sf_*`, sleep, curve type) are listed and left as they are on the device.

## SHIFT and POV (capture `*-save-pov-shift.hidlog` on the AeroMax, 20260105, 2026-11-27)

Test: POV1 = 4B4W, POV2 = 8B8W; S0 LED = On-board #02 colour R1 G2 B3 (57); S3 colour magenta (51) on On-board #02 (button/type left unset). Official save completed; restored afterwards with `vpc-write --restore`, stick identical to its backup.

- **S0 LED** (shown when no shift layer is active): LED tag at 0x260, colour at 0x261 (`02`, `39`).
- **S1–S5** = indication slots 1–5 (0x242 `33`, 0x252 `02` for S3). Button = physical shift button.
- **POV**: 0x33F = 2 bits per POV (OFF/4B4W/4B8W/8B8W = 0–3; the tool also offers AXIS(), code unknown); `0d` = POV1 4B4W + POV2 8B8W. The same value is copied at 0x22F.
- **0x33E = number of buttons the device reports over USB** = highest used logical button − buttons taken by POVs (4B4W and 4B8W take 4, 8B8W takes 8). POV captures A–D (`*-pov-*.hidlog`, AeroMax, 2026-11-27): 4B4W → `01`/32, 4B8W → `02`/32, 8B8W → `03`/28, 4B4W+4B4W → `05`/28, plus 4B4W+8B8W → `0d`/24. `vpc-write` reproduces all five official writes byte for byte, and recomputes 0x33E and the 0x22F copy whenever `povN` or `bN.phys` changes.
- **Linux shows only one hat** with two POVs set, although the USB descriptor declares 2 hat switches: the kernel maps duplicate hat usages onto ABS_HAT0. Possible fix, untested: the HID quirk `HID_QUIRK_INCREMENT_USAGE_ON_DUPLICATE`.
- **A POV is built from the first logical rows of the button map**: POV1 = logical rows 1–4 (U, R, D, L) for 4B4W/4B8W, or rows 1–8 for 8B8W; POV2 takes the next rows, and so on. The official tool's profile labels those rows `POV1 U`, `POV1 R`, … and numbers the remaining rows from `Button 1`, so every later button moves down. On the AeroMax rows 1–4 are physical buttons 1–4. To turn a hat into a POV, map its four directions into rows 1–4 (physical U/R/D/L), then set the POV. *(An earlier note here said POV1 took the top hat, logical 8–11. That was wrong; the live test only showed the renumbering by 4, and the official profiles' `POV1 U/R/D/L` rows settle it.)* Linux showed no hat events in the live test (not diagnosed).
- **0x2C4: hardware boards** ("Sticks (Shift registers)"), 4 × 3 bytes: `1 << port`, board type id, `0x80 | button bytes`. AeroMax `20 1d 8d` = port 5, grip 0x1d, 13 bytes; panel `20 10 86` = port 5, 6 bytes. Read-only.
- The colour picker's OFF/30 %/60 %/100 % boxes are the 0–3 levels of the colour byte.

## Encoders, toggles, timers (capture `*-save-panel-toggle-encoder.hidlog`, 2026-11-27)

Test on the panel: toggle pairs 1–2 = 27/28, 29/30; encoder 1 = EncoderScroll; timers encoder 40 ms, button 140 ms, long 160 ms. Result: 0x292 `55` → `72`, 0x293 `06` → `0a`, 0x294 `01` → `02`, 0x2AC–0x2AF `1b 1c 1d 1e`. Option lists come from the 20260723 tool's form data.

**Incident:** the official tool (under Wine) raised an error ("line:0") after writing calibration pages 1–2 and never sent the `03`/`04` commit. The panel kept the new data with checksum `00 00` and device-managed bytes `00 00`, but still answered reads. `vpc-write --restore <backup> --yes` finished a proper save, and the panel matched its backup exactly again, checksum included. Lesson: after any official-tool error, read the device before unplugging it; an uncommitted save can be finished or reverted from Linux.

## Panel #2 (3344:425a, fw 20260723), 2026-11-27

- Linux write verified: `vpc-write --pid 425a --set master.led1=blue --yes` (user saw LED 1 turn blue), then set back to 8; panel identical to its backup afterwards.
- 17 on-board (master) LEDs, no add-boards. Indication: button 40 TGL → LED 6 green; 41 → LEDs 8–10 dim red; 42 → LEDs 8–10 dim green.
- Controls by logical button (`tools/vpc-buttons`, read-only evdev watcher): 1–22 = 11 momentary rockers (pairs, even = first direction), 23–26 = 4-way hat, 27/28 and 29/30 = two maintained 2-position toggles, knobs: push 31/34/37, turns 32–33/35–36/38–39 (mode Encoder), 40 = push button, 41/42 = maintained 3-way switch (centre = no button).

## Buttons (capture `*-buttons.hidlog` + profile diff leds.xml → buttons.xml, 2026-11-27)

Profile `BUTTONS_TABLE` row L (Logic, Physical, Mode, Shift) ↔ config bytes 0x01A+L (physical) and 0x09A+L (mode | shift<<5).

- **Mode** = index in the tool's list: 0 Normal, 1 Inverted, 2 Toggle, 3 Toggle on Release, 4 Toggle Pulse, 5 Toggle Pulse on Release, 6 Encoder, 7 Encoder(Buffer), 8 Click on Push, 9 Click on Release, 10 Click on Push & on Release, 11 Click after short press, 12 Click after long press, 13 Pulse, 14 Pulse Inverted, 15 Long Press, 16 Long Press Inverted, 17 Long Press Pulse, 18 Long Press Pulse Inverted. Captured: 0, 1, 2, 4, 18 (`01 02 04 12`); the rest follow the list order.
- **Shift** code = 0 for OFF, n+1 for SHFTn: SHFT0 `20`, SHFT1 `40`, SHFT2 `60`, SHFT3 `80`, SHFT5 `c0` captured.
- Factory AeroMax map: logical 1–24 = physical 1–24 (13–24 on SHFT1), 25–36 = physical 13–24 on SHFT2, 37–128 unused.
- Still undecoded on the BUTTON tab: toggles `tgl_a/b_01..12` (24 digits, probably 0x003–0x01A), encoders, ALPS hats, POV settings and timers.

## LEDs (capture `*-leds.hidlog` + profile diff test.xml → leds.xml, 2026-11-27)

- **Colour byte** `0bBBGGRR`, 2 bits per channel (levels 0–3); identical to the profile XML `Data` numbers. 2 = medium red, 8 = medium green, 32 = medium blue, 40 = turquoise (G2 B2).
- **Per-LED colours are calibration page 2** (`ff 57 02`, same CRC rule as the other pages), one byte per LED at index Tag−1. Tags follow the profile: master/on-board `cnt_led_rgb_01..20` = 1–20, slave boards `sr_0N_led_MM` = 20·N + MM (sr1 = 21–40 … sr4 = 81–100). The AeroMax grip is slave 1 (`[CDT_AERO-R]`), LEDs 01 and 02 in the UI. Bytes 100–125 have always been zero.
- The `*_led_rgb_all` profile fields (26) are only the UI's "set all" picker; nothing stores them. "SET ALL SR1" writes all 20 sr1 bytes.
- Changing "all LEDs" to 2 changed sr1 bytes 20–39 from `20 20 00…` to `02`×20; the tool's page-2 write is reproduced byte for byte by `vpclib.led_page_with`.
- **Simple indication** (config 0x230–0x25F, slots 1–16). The tool's UI and profile show slots 9–16 (`rgb_mode_09..16`, `btn_mode_*`, `typ_mode_*` ON/OFF). Changing slot 9 from colour 2 to 40 changed 0x248 `42` → `68`. Slots 1–5 are **SHIFT S1–S5** (SHIFT Setup panel: `btn_mode_1..5`, `typ_mode_1..5`, `rgb_mode_1..5`): the AeroMax's shift buttons 25 and 26 light sr1 LED 1 blue (`60`) or green (`48`) to show the active layer. *(Earlier notes called these hidden factory indication slots; corrected after the POV/SHIFT capture.)*
- No live LED command was seen: colours are applied by the normal save. The save also zeroed LOW/HGH of the no-centre axes rZ and Slider in page 1 (official-tool behaviour, seen before).
- After the commit the tool sent `0d 00 00 01` / `ff 57 00 …` / `0e` to the already-deleted hidraw node, so it never reached the device (page 0 read back unchanged). Purpose unknown; don't reproduce it.

## Next captures needed

1. ~~Change one deadzone, then save~~ (done: `20261126-222210-20260105-save-deadzone.hidlog`)
2. ~~Change one curve point and save~~ (done: `*-save-curve.hidlog`, X centre 50 → 88 = byte 0x200)
3. Run calibration: see how calibration pages are written.

## Native reader

`tools/vpc-dump` (also on PATH) reads all of the above directly over hidraw without Wine, using only
`02 01` memory reads, `ff 52` calibration reads and report 0x03 polls. Checked 2026-11-26: its image
matches the official tool's read byte for byte, except the device-managed bytes 0x000–0x001 and 0x30C–0x30D.

## Native writer

`tools/vpc-write` (also on PATH) replays the official save sequence (see "Save sequence") via
`tools/vpclib.py`: dry run by default, `--yes` to write, backup to `analysis/backups/` first,
per-block read-back verify before the commit, re-read after reconnect.

First write from Linux, 2026-11-26: X deadzone 5 % → 2 %, X curve centre 88 → 50. Every block
verified; after reconnect the image matched the pre-test baseline byte for byte, and the device
checksum returned to `24 0e`, its original value. Same content gives the same checksum, so the
checksum is a pure function of the image.

## Axis records (0x11B + 19·n, n = 0..7)

Decoded by matching against the official tool's auto-saved profile (`AXES_TABLE`), live device
read on 2026-11-26: **167 of 171 fields match** (`tools/check_profile.py`). The 4 mismatches are
the rZ/Slider centre calibration values the tool zeroed in a later save. Every non-zero record byte
is accounted for. Column names are the profile's.

| Byte | Field | Encoding |
|---|---|---|
| +0 | Num | axis number 1–8 → P1..P8 = X, Y, Z, rX, rY, rZ, Slider, Dial |
| +1 | Source | `04` VPC_Sens, `05` VPC_Stick |
| +2 | Port, Sub.Port | low nibble = port, high nibble = sub-port |
| +3 | Calibration | bit 6 (`40`) = With center, else No center |
| +4 | Inversion, Smooth | bit 7 = inverted; low bits `01` = x2, `03` = x4 (other smoothing values not seen yet) |
| +5 | Curve type | `00` Disabled, `n` = Curve set #n |
| +9 | DZ LOW, DZ BEG | high nibble = LOW %, low nibble = BEG %, 0 = OFF. X confirmed by capture (LOW 2→5) |
| +10 | DZ HGH, DZ END | high nibble = HGH %, low nibble = END % |
| +11 | DZ DYN | value as-is (0, 50) |
| +13..+15 | Log.LOW, Log.HGH, Log.END | values as-is (50/50/100 centred, 0/0/100 not) |
| +6..+8, +12, +16..+18 | — | zero on every axis; meaning unknown |

Calibration page 1 holds 7 groups of 9 bytes: Cal.BEG, Cal.LOW, Cal.HGH, Cal.END (u16 LE) + flag.
Flag bit 1 (`02`) = Offset 90° (Y and Slider; matches the profile). No group for P8 (Dial).
**Write-confirmed** (batch capture `*-save-batch1.hidlog`, 2026-11-26): inversion (+4 bit 7), smoothing
x4→x2 (+4 low bits `03`→`01`), curve select (+5), DZ BEG/END (+9/+10 low nibbles), DZ LOW/HGH (high
nibbles), DZ DYN (+11, stored as entered: 200 = `c8`). Curve points: set N point M = byte
0x200 + 12·(N−1) + (M−1); profile field `CURVES/grp_crv_N/crv_eq_<a..d>_<MM>`. `vpc-write`
reproduces the official tool's batch write byte for byte.

Not yet confirmed: Source/Port/Sub.Port and Calibration type (+1..+3, profile match only), the
calibration flag/offset bit, smoothing codes other than x2/x4.

## Known issue: the official tool under Wine can lose the device after a save

In the batch save the stick took ~4 s to re-enumerate (22:56:10 → 22:56:14) instead of ~1 s; the
tool kept using the deleted hidraw node and never picked up the new one. The save itself was complete
(verified by readback). Workaround: close and reopen the tool. `vpc-write` waits up to 15 s and is
unaffected.

## Calibration (capture `*-calibrate.hidlog`, all 7 axes, 2026-11-26)

- During calibration the official tool only **reads**: it polls report 0x03 (~8 Hz) for raw values
  and computes the result on the PC. No special device mode or command.
- When calibration ends it pushes the new page live: `02 0d`, `ff 57 01 <page>`, `02 0e`. So
  `0d`/`0e` bracket a calibration-page transfer, which also matches the read pattern
  (`0d`, `ff 52 00`, `0e`, `ff 52 01/02`). SAVE VPC DEVICE then makes it permanent (page 1 is
  written again inside the normal save). The config memory doesn't change.
- New values per axis: BEG/END a few counts inside the min/max seen in the raw stream, LOW = HGH =
  resting position. No-centre axes (rZ, Slider) also get LOW/HGH = current position; some later saves
  zero them. The tool's exact smoothing isn't reproduced: the best guess is within 1–15 counts (<0.2 %).
- **Every calibration page (0, 1, 2) ends in CRC-16/CCITT-FALSE over bytes 0–125, stored
  little-endian at 126–127.** The PC computes it (the device doesn't). Checked on 62/62 captured page
  transfers. `vpclib.cal_page1_with()` rebuilds the official page 1 byte for byte.
- Page 0 (hardware ID / runtime data) and page 2 (mostly zero) aren't modified by calibration.

`tools/vpc-calibrate`: timed MOVE / CENTRE phases on the raw stream, extremes pulled in by
`--margin` % (default 0.2), skips axes that barely moved, dry run unless `--yes`, writes through
the normal save, then verifies page 1 and the config memory after reconnect.
- 2026-11-26 dry run of all axes at once: X/Y/rX/rY were moved only partly (Y low side 18 % of the
  official travel) but passed the old 50 %-of-total check. Rule tightened: a centred axis needs each
  side ≥ 90 % of the old side; a no-centre axis needs total ≥ 90 %. rZ didn't move during the run
  (1888–1892), so which physical control it is remains unknown.
- 2026-11-26 23:31: **first calibration written from Linux.** All 7 axes, measured one control per run
  (values in `analysis/calibration-20261126.json`), written with `vpc-calibrate --apply … --min-travel 95 --yes`.
  Read back after reconnect: page 1 matches, all three page CRCs valid, config memory unchanged.
  Previous (official) calibration: `analysis/backups/20261126-233113-44c4-before-calibrate-cal.bin`.
- `vpc-calibrate --restore-cal <backup>-cal.bin`: restores calibration pages 1–2 from a backup. It
  refuses wrong-size files, any page failing its CRC, and a page-0 hardware ID that doesn't match the
  connected stick. Dry run unless `--yes`; backs up first; verifies pages after reconnect.

## Self-test findings (2026-11-27)

- **POV + button count:** turning POV1 on changes the USB descriptor at the next
  enumeration (panel 42 → 38 buttons + 1 hat; throttle 70 → 66 + 1 hat).
- **Axis invert bit:** setting the invert bit (axis record +4, bit 7) flips the reported
  value (throttle P1 at idle: 0 → 60000).
- **Clearing a whole axis record does not remove the axis.** Throttle P5 (Dial)
  zeroed: the joystick still declared 7 axes. The descriptor declares one 16-bit slot
  per record position (P1..P8, usage = that record's HID axis, or constant padding),
  but its contents don't simply follow byte +0 of the record. What drives axis
  presence is not known.
- **Wine leaks hidraw numbers.** Wine's winedevice.exe keeps every hidraw node it
  opened, even after the device has gone. After many saves all 64 numbers were taken,
  and the panel came back with its config interface bound only as hiddev.
