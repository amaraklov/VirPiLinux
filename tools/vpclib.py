"""Shared transport for VIRPIL VPC config interfaces over Linux hidraw.

Protocol notes: analysis/protocol.md. Reads are safe; the save sequence in
`save_image` mirrors the official VPC Configuration Tool 20260105 exactly as
captured (commands, order, timing).
"""
import fcntl, glob, json, os, re, time

VERSION = '0.1.0-beta.1'      # release tag v<VERSION>; see CHANGELOG.md

VID = 0x3344
MEM_SIZE = 0x400
MEM_READ_END = 0x360          # range the official tool reads
WRITE_END = 0x3E0             # official save writes 0x000..0x3DF (31 blocks)
INFO_ADDR, INFO_LEN = 0x3F0, 0x10
DEVICE_MANAGED = (0x000, 0x001, 0x30C, 0x30D)   # sent as 00, device fills in

def _ioc_rw(nr, size):
    return (3 << 30) | (size << 16) | (ord('H') << 8) | nr
def HIDIOCSFEATURE(n): return _ioc_rw(0x06, n)
def HIDIOCGFEATURE(n): return _ioc_rw(0x07, n)

def config_interfaces():
    """Yield (hidraw path, pid, name, usb serial) for VIRPIL vendor-page interfaces."""
    for d in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        try:
            ue = open(f'{d}/device/uevent').read()
            desc = open(f'{d}/device/report_descriptor', 'rb').read()
        except OSError:
            continue
        f = dict(l.split('=', 1) for l in ue.splitlines() if '=' in l)
        try:
            _, vid, pid = f.get('HID_ID', '').split(':')
        except ValueError:
            continue
        if int(vid, 16) != VID or not desc.startswith(b'\x06\x00\xff'):
            continue
        yield f'/dev/{os.path.basename(d)}', int(pid, 16), f.get('HID_NAME', ''), f.get('HID_UNIQ', '')

def find(pid=None):
    devs = [d for d in config_interfaces() if pid is None or d[1] == pid]
    return devs[0] if devs else None

def wait_for(pid, serial=None, timeout=10.0, not_path=None):
    """Wait for a device to (re)appear after it re-enumerates."""
    end = time.time() + timeout
    while time.time() < end:
        for d in config_interfaces():
            if d[1] == pid and (not serial or d[3] == serial) and d[0] != not_path:
                time.sleep(0.5)          # let udev finish permissions
                return d
        time.sleep(0.2)
    return None

def u16(b, i): return b[i] | b[i + 1] << 8

class Dev:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDWR)
    def close(self):
        os.close(self.fd)
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

    def set_feature(self, data):
        buf = bytearray(data)
        fcntl.ioctl(self.fd, HIDIOCSFEATURE(len(buf)), buf)
    def get_feature(self, report_id, length):
        buf = bytearray(length); buf[0] = report_id
        fcntl.ioctl(self.fd, HIDIOCGFEATURE(length), buf, True)
        return bytes(buf)

    @staticmethod
    def _cmd(cmd, addr=0, length=0, data=b'', extra=b''):
        req = bytearray(37)
        hdr = bytes([0x02, cmd, addr & 0xFF, addr >> 8, length]) + extra
        req[0:len(hdr)] = hdr
        req[5:5 + len(data)] = data
        return req

    # --- reads ------------------------------------------------------------
    def read_mem(self, addr, length=0x20):
        req = self._cmd(0x01, addr, length)
        for _ in range(3):
            self.set_feature(req)
            time.sleep(0.024)
            r = self.get_feature(0x02, 37)
            if r[1:5] == req[1:5]:
                return r[5:5 + length]
            time.sleep(0.03)
        raise IOError(f'no matching reply for read 0x{addr:03x} (got {r[:5].hex(" ")})')

    def read_image(self, end=MEM_READ_END):
        img = bytearray(b'\xff' * MEM_SIZE)
        img[INFO_ADDR:INFO_ADDR + INFO_LEN] = self.read_mem(INFO_ADDR, INFO_LEN)
        for a in range(0, end, 0x20):
            img[a:a + 0x20] = self.read_mem(a)
        return img

    def read_cal_page(self, page):
        """Return the 128 data bytes of calibration page `page` (0..2)."""
        req = bytearray(131); req[0:3] = bytes([0xFF, 0x52, page])
        self.set_feature(req)
        time.sleep(0.034)
        r = self.get_feature(0xFF, 131)
        return r[:3], r[3:]

    def read_status(self):
        return self.get_feature(0x03, 209)

    # --- save (mirrors the official tool) -----------------------------------
    def save_image(self, img, cal_pages, log=print):
        """Write config image 0x000..0x3DF, verify each block, write back
        calibration pages 1 and 2 unchanged, then commit. Raises before the
        commit if any block fails to verify."""
        img = bytearray(img)
        for a in DEVICE_MANAGED:
            img[a] = 0x00
        log('  enter save mode')
        self.set_feature(bytes.fromhex('026500000001') + bytes(31))   # as captured
        time.sleep(0.52)
        self.set_feature(bytes.fromhex('020d00000001') + bytes(31))
        time.sleep(0.024)
        for a in range(0, WRITE_END, 0x20):
            blk = bytes(img[a:a + 0x20])
            self.set_feature(self._cmd(0x02, a, 0x20, blk))
            time.sleep(0.120)
            back = self.read_mem(a)
            if back != blk:
                raise IOError(f'verify failed at 0x{a:03x}: wrote {blk.hex()} read {back.hex()}'
                              ' -- stopped BEFORE commit')
            time.sleep(0.011)
        log(f'  wrote and verified {WRITE_END // 0x20} blocks')
        for page in (1, 2):
            data = cal_pages[page]
            assert len(data) == 128
            self.set_feature(bytes([0xFF, 0x57, page]) + bytes(data))
            time.sleep(0.020)
        log('  calibration pages 1-2 written')
        time.sleep(0.230)
        tail = bytes(img[0x3C0:0x3E0])
        self.set_feature(bytes([0x02, 0x03, 0xC0, 0x03, 0x20]) + tail)
        time.sleep(0.015)
        self.set_feature(bytes([0x02, 0x04, 0xC0, 0x03, 0x20]) + tail)
        log('  commit sent; device will re-enumerate')

# --- decoding (layout for firmware 20260105, see analysis/protocol.md) --------
AXIS_REC_BASE, AXIS_REC_LEN, AXIS_COUNT = 0x11B, 19, 8
AXIS_NAMES = ['X', 'Y', 'Z', 'rX', 'rY', 'rZ', 'Slider', 'Dial']
# Physical controls by axis slot (P1..P8), per device PID (from the user)
CONTROL_LABELS = {0x44C4: ['stick X', 'stick Y', 'twist', 'mini-stick X', 'mini-stick Y',
                           'brake lever', 'mini throttle', '(unused)'],
                  # VMAX Prime Throttle, by slot P1..P8 (from the user, 2026-11-27)
                  0x8196: ['left throttle', 'right throttle', 'flaps/MVR', 'side slider',
                           'top dial', 'mini-stick Y', 'mini-stick X', '(unused)']}
SOURCES = {0x04: 'VPC_Sens', 0x05: 'VPC_Stick'}
SMOOTH = {0x01: 'x2', 0x03: 'x4', 0x05: 'x6'}   # seen so far; pattern: code n = x(n+1)

def _dz(n):
    return 'OFF' if n == 0 else f'{n}%'

def decode_axes(img, cal_page1=None):
    """Return one dict per axis record, keyed like the profile's AXES_TABLE
    columns where a field has been matched to one."""
    axes = []
    for i in range(AXIS_COUNT):
        a = AXIS_REC_BASE + i * AXIS_REC_LEN
        r = img[a:a + AXIS_REC_LEN]
        d = {
            'rec_addr': a,
            # Num = record position; byte +0 = which HID axis it drives (0 = none).
            # (On the AeroMax these coincide; the VMAX throttle showed the difference.)
            'Num': f'P{i + 1}',
            'Name': AXIS_NAMES[r[0] - 1] if 1 <= r[0] <= 8 else ('---' if r[0] == 0 else '?'),
            'Source': SOURCES.get(r[1], f'0x{r[1]:02x}'),
            'Port': str(r[2] & 0x0F),
            'Sub.Port': str(r[2] >> 4),
            'Calibration': 'With center' if r[3] & 0x40 else 'No center',
            'Inversion': 'True' if r[4] & 0x80 else 'False',
            'Smooth': SMOOTH.get(r[4] & 0x7F, f'x{(r[4] & 0x7F) + 1}?' if r[4] & 0x7F else 'OFF?'),
            'Curve type': f'Curve set #{r[5]}' if r[5] else 'Disabled',
            'DZ BEG': _dz(r[9] & 0x0F), 'DZ LOW': _dz(r[9] >> 4),
            'DZ HGH': _dz(r[10] >> 4), 'DZ END': _dz(r[10] & 0x0F),
            'DZ DYN': str(r[11]),
            'Log.LOW': str(r[13]), 'Log.HGH': str(r[14]), 'Log.END': str(r[15]),
            'unknown_bytes': {k: r[k] for k in (3, 6, 7, 8, 12, 16, 17, 18)
                              if r[k] != 0 and not (k == 3 and r[k] in (0x00, 0x40))},
            'raw': bytes(r),
        }
        if cal_page1 is not None and i < 7:
            g = cal_page1[i * 9: i * 9 + 9]
            d.update({'Cal.BEG': str(u16(g, 0)), 'Cal.LOW': str(u16(g, 2)),
                      'Cal.HGH': str(u16(g, 4)), 'Cal.END': str(u16(g, 6)),
                      'cal_flag': g[8],
                      # flag = offset in 45° steps (2 = 90° AeroMax; 3/4/5 = 135/180/225° throttle)
                      'Offset': f'{g[8] * 45}°' if g[8] else '---'})
        if r[0] == 0:          # unused record: the profile shows '---' everywhere
            for k in list(d):
                if k not in ('rec_addr', 'Num', 'unknown_bytes', 'raw', 'cal_flag'): d[k] = '---'
            d['unknown_bytes'] = {}
        axes.append(d)
    return axes

def decode_curves(img):
    """Curve rows at 0x200: 4 rows of 12 bytes (11 points + 00)."""
    return [list(img[0x200 + 12 * i: 0x200 + 12 * i + 11]) for i in range(4)]

# --- calibration page 1 (7 groups x 9 bytes: BEG, LOW, HGH, END u16 LE + flag) --
CAL_AXES = 7

def cal_groups(page1):
    return [dict(BEG=u16(page1, i * 9), LOW=u16(page1, i * 9 + 2), HGH=u16(page1, i * 9 + 4),
                 END=u16(page1, i * 9 + 6), flag=page1[i * 9 + 8]) for i in range(CAL_AXES)]

def crc16_ccitt_false(data):
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c

def cal_page_crc_ok(page):
    c = crc16_ccitt_false(page[:126])
    return (page[126], page[127]) == (c & 0xFF, c >> 8)      # little-endian

def cal_page_fix_crc(page):
    """Calibration pages end in CRC-16/CCITT-FALSE over bytes 0..125 (computed by the
    PC tool, not the device), stored little-endian in bytes 126..127."""
    p = bytearray(page); c = crc16_ccitt_false(p[:126])
    p[126], p[127] = c & 0xFF, c >> 8
    return bytes(p)

def cal_page1_with(page1, updates):
    """Return a copy of page 1 with {axis_index: dict(BEG,LOW,HGH,END)} applied.
    Flags and every other byte are kept; the page CRC is recomputed."""
    if not cal_page_crc_ok(page1):
        raise ValueError('existing calibration page fails its CRC; refusing to build on it')
    p = bytearray(page1)
    for i, g in updates.items():
        for off, k in ((0, 'BEG'), (2, 'LOW'), (4, 'HGH'), (6, 'END')):
            v = int(g[k]); assert 0 <= v <= 0xFFFF
            p[i * 9 + off] = v & 0xFF; p[i * 9 + off + 1] = v >> 8
    return cal_page_fix_crc(p)

def raw_axes(status):
    return [u16(status, 5 + 2 * i) for i in range(CAL_AXES)]

# --- LEDs (capture *-leds.hidlog + profile diff, 2026-11-27) -------------------
# Colour byte: 0bBBGGRR, 2 bits per channel (0-3). 2 = medium red, 32 = medium blue,
# 40 = turquoise. Same numbers as the profile XML 'Data' of LED fields.
# Per-LED colours live in calibration page 2: byte (tag-1), 20 LEDs per group:
#   master (on-board) 0-19, slave 1..4 at 20, 40, 60, 80. Tag = profile 'Tag'.
LED_PAGE = 2
LED_GROUPS = {'master': 0, 'sr1': 20, 'sr2': 40, 'sr3': 60, 'sr4': 80}
LEDS_PER_GROUP = 20
# Simple LED indication: 16 slots, columns of 16 bytes in the config image.
# The official tool shows slots 9-16 (rgb_mode_09..16); 1-2 are factory-set.
IND_BTN, IND_COL, IND_LED, IND_SLOTS = 0x230, 0x240, 0x250, 16
IND_ON, IND_TGL = 0x40, 0x80   # type in the colour byte: bit 6 = ON, bit 7 = TGL (panel), none = OFF

COLOUR_NAMES = {'off': 0x00, 'red': 0x03, 'green': 0x0C, 'blue': 0x30, 'yellow': 0x0F,
                'cyan': 0x3C, 'turquoise': 0x28, 'magenta': 0x33, 'white': 0x3F,
                'orange': 0x07, 'purple': 0x22}

def colour_parse(s):
    """'red', '40', or 'R,G,B' with levels 0-3 -> colour byte 0..63."""
    s = s.strip().lower()
    if s in COLOUR_NAMES: return COLOUR_NAMES[s]
    if ',' in s:
        r, g, b = (int(x) for x in s.split(','))
        if not all(0 <= x <= 3 for x in (r, g, b)): raise ValueError('R,G,B levels are 0-3')
        return r | g << 2 | b << 4
    v = int(s, 0)
    if not 0 <= v <= 63: raise ValueError('colour number must be 0-63')
    return v

def colour_str(c):
    names = {v: k for k, v in COLOUR_NAMES.items()}
    rgb = f'R{c & 3}G{c >> 2 & 3}B{c >> 4 & 3}'
    return f'{c:2d} {rgb}' + (f' {names[c]}' if c in names else '')

def led_tag(group, n):
    if group not in LED_GROUPS: raise ValueError(f'LED group must be one of {list(LED_GROUPS)}')
    if not 1 <= n <= LEDS_PER_GROUP: raise ValueError('LED number must be 1-20')
    return LED_GROUPS[group] + n          # 1-based, as the profile's Tag

def led_tag_str(tag):
    if tag == 0: return '-'
    for g, base in LED_GROUPS.items():
        if base < tag <= base + LEDS_PER_GROUP: return f'{g}.led{tag - base}'
    return f'tag {tag}'

def decode_indication(img):
    def typ(c):
        return {0: 'OFF', IND_ON: 'ON', IND_TGL: 'TGL'}.get(c & 0xC0, f'0x{c & 0xC0:02x}?')
    return [dict(slot=i + 1, button=img[IND_BTN + i], type=typ(img[IND_COL + i]),
                 on=bool(img[IND_COL + i] & 0xC0), colour=img[IND_COL + i] & 0x3F,
                 led=img[IND_LED + i]) for i in range(IND_SLOTS)]

def led_page_with(page2, colours):
    """Copy of page 2 with {tag: colour} applied and the CRC recomputed."""
    if not cal_page_crc_ok(page2):
        raise ValueError('existing LED page fails its CRC; refusing to build on it')
    p = bytearray(page2)
    for tag, c in colours.items():
        assert 1 <= tag <= 100 and 0 <= c <= 63
        p[tag - 1] = c
    return cal_page_fix_crc(p)

# --- Buttons (capture *-buttons.hidlog + profile diff, 2026-11-27) -------------
# Logical button L (1..128): physical button at BTN_PHYS+L (0 = unused, '---'),
# mode/shift byte at BTN_MODE+L: low 5 bits = mode index in BUTTON_MODES,
# bits 5-7 = shift: 0 = OFF, n+1 = SHFTn (SHFT0..SHFT5).
BTN_PHYS, BTN_MODE, BTN_COUNT = 0x01A, 0x09A, 128
BUTTON_MODES = ['Normal', 'Inverted', 'Toggle', 'Toggle on Release', 'Toggle Pulse',
                'Toggle Pulse on Release', 'Encoder', 'Encoder(Buffer)', 'Click on Push',
                'Click on Release', 'Click on Push & on Release', 'Click after short press',
                'Click after long press', 'Pulse', 'Pulse Inverted', 'Long Press',
                'Long Press Inverted', 'Long Press Pulse', 'Long Press Pulse Inverted']
# confirmed by capture: indices 0, 1, 2, 4, 18 and shifts OFF, 0, 1, 2, 3, 5

def _key(s): return ''.join(ch for ch in s.lower() if ch.isalnum())

def button_mode_parse(s):
    s = s.strip()
    if s.isdigit():
        v = int(s)
        if not 0 <= v < len(BUTTON_MODES): raise ValueError(f'mode index must be 0-{len(BUTTON_MODES) - 1}')
        return v
    for i, m in enumerate(BUTTON_MODES):
        if _key(m) == _key(s): return i
    raise ValueError(f'unknown button mode {s!r}; one of: ' + ', '.join(BUTTON_MODES))

def shift_parse(s):
    s = s.strip().lower()
    if s in ('off', '-', 'none'): return 0
    s = s.removeprefix('shft').removeprefix('shift')
    v = int(s)
    if not 0 <= v <= 5: raise ValueError('shift must be OFF or 0-5 (SHFT0..SHFT5)')
    return v + 1

def shift_str(code): return 'OFF' if code == 0 else f'SHFT{code - 1}'

def decode_buttons(img):
    out = []
    for L in range(1, BTN_COUNT + 1):
        m = img[BTN_MODE + L]
        out.append(dict(logical=L, physical=img[BTN_PHYS + L], mode=m & 0x1F, shift=m >> 5))
    return out

# Physical controls by logical button, per device PID (vpc-buttons runs, 2026-11-27).
# Panel #2 names describe behaviour; the user can rename them.
def _panel2_labels():
    lab = {}
    for r, b in enumerate(range(1, 23, 2), 1):       # 11 momentary rockers, even = first direction
        lab[b + 1] = f'rocker {r} A'; lab[b] = f'rocker {r} B'
    lab.update({23: 'hat 23', 24: 'hat 24', 25: 'hat 25', 26: 'hat 26',
                27: 'toggle 1 pos A', 28: 'toggle 1 pos B', 29: 'toggle 2 pos A', 30: 'toggle 2 pos B',
                31: 'knob 1 push', 32: 'knob 1 turn', 33: 'knob 1 turn',
                34: 'knob 2 push', 35: 'knob 2 turn', 36: 'knob 2 turn',
                37: 'knob 3 push', 38: 'knob 3 turn', 39: 'knob 3 turn',
                40: 'push button (LED 6 toggle)', 41: '3-way switch pos 1', 42: '3-way switch pos 3'})
    return lab
def _aeromax_labels():
    # Physical hats (vpc-buttons, 2026-11-27): top hat phys 7 push, 8-11 up/right/down/left;
    # thumb hat 14 push, 15-18; pinky hat 20 push, 21-24. Logical 13-24 = SHFT1, 25-36 = SHFT2.
    lab = {7: 'top hat push', 8: 'top hat up', 9: 'top hat right', 10: 'top hat down', 11: 'top hat left'}
    for base, layer in ((0, 'S1'), (12, 'S2')):
        for off, name in ((14, 'thumb hat push'), (15, 'thumb hat up'), (16, 'thumb hat right'),
                          (17, 'thumb hat down'), (18, 'thumb hat left'), (20, 'pinky hat push'),
                          (21, 'pinky hat up'), (22, 'pinky hat right'), (23, 'pinky hat down'),
                          (24, 'pinky hat left')):
            lab[off + base] = f'{name} ({layer})'
    return lab
BUTTON_LABELS = {0x425A: _panel2_labels(), 0x44C4: _aeromax_labels()}

def button_mode_str(i):
    return BUTTON_MODES[i] if i < len(BUTTON_MODES) else f'mode {i}?'

# --- Encoders, toggles, ALPS hats, timers (2026-11-27) -------------------------
# Encoders/toggles/timers confirmed by capture *-save-panel-toggle-encoder.hidlog
# (official save stopped before its commit; values read back from the panel).
# ALPS hats: matched to the throttle profile (alps_*), not write-captured.
ENC_BASE, ENC_COUNT = 0x294, 8           # per encoder: mode, A button, B button (physical)
ENC_MODES = ['---', 'EncoderDial', 'EncoderScroll']
TGL_BASE, TGL_COUNT = 0x2AC, 12          # per toggle pair: A, B (physical buttons)
ALPS_BASE, ALPS_COUNT = 0x262, 8         # per hat: mode, centre, up, right, down, left
ALPS_MODES = ['---', '4W', '8W']         # 4W seen on the throttle; 8W assumed = 2
ALPS_DIRS = ['center', 'up', 'right', 'down', 'left']
TIMER_ADDR, LONG_ADDR = 0x292, 0x293     # 0x292: high nibble button delay, low nibble encoder delay
DELAY_MS = [0, 20, 40, 60, 80, 100, 120, 140]          # index; 100 ms (5) is the default
LONG_MS = [16 * i for i in range(15)]                  # index; 96 ms (6) is the default

def decode_extras(img):
    enc = [dict(n=i + 1, mode=img[ENC_BASE + 3 * i], a=img[ENC_BASE + 3 * i + 1],
                b=img[ENC_BASE + 3 * i + 2]) for i in range(ENC_COUNT)]
    tgl = [dict(n=i + 1, a=img[TGL_BASE + 2 * i], b=img[TGL_BASE + 2 * i + 1]) for i in range(TGL_COUNT)]
    hats = [dict(n=i + 1, mode=img[ALPS_BASE + 6 * i],
                 **{d: img[ALPS_BASE + 6 * i + 1 + k] for k, d in enumerate(ALPS_DIRS)})
            for i in range(ALPS_COUNT)]
    t = img[TIMER_ADDR]
    timers = dict(button=t >> 4, encoder=t & 0x0F, long=img[LONG_ADDR])
    return enc, tgl, hats, timers

def ms_index(table, s, what):
    v = int(s.strip().lower().removesuffix('ms').strip())
    if v not in table: raise ValueError(f'{what} must be one of {table} ms')
    return table.index(v)

def name_index(names, s, what):
    s = s.strip()
    if s.isdigit() and int(s) < len(names): return int(s)
    for i, n in enumerate(names):
        if _key(n) == _key(s) or (n == '---' and _key(s) in ('off', 'none', '')): return i
    raise ValueError(f'{what} must be one of {names}')

# --- SHIFT, POV, hardware boards (capture *-save-pov-shift.hidlog, 2026-11-27) ----
# SHIFT S1..S5 = indication slots 1..5 (button = physical shift button, type, LED + colour).
SHIFT0_LED, SHIFT0_COL = 0x260, 0x261    # S0 (no shift active) LED tag and colour
# POV: 2 bits per POV (POV1 = bits 0-1 ...), stored at POV_ADDR and copied at POV_COPY.
# BTN_TOTAL = USB button count = highest used logical button - buttons taken by POVs
# (4B4W/4B8W take 4, 8B8W takes 8). Fits 5 captures (*-pov-*.hidlog, *-save-pov-shift).
POV_ADDR, POV_COPY, BTN_TOTAL = 0x33F, 0x22F, 0x33E
POV_MODES = ['OFF', '4B4W', '4B8W', '8B8W']        # AXIS() also offered by the tool; code unknown
POV_BUTTONS = [0, 4, 4, 8]

def expected_button_total(img):
    used = [L for L in range(1, BTN_COUNT + 1) if img[BTN_PHYS + L]]
    taken = sum(POV_BUTTONS[(img[POV_ADDR] >> (2 * i)) & 3] for i in range(4))
    return max(max(used, default=0) - taken, 0)

def fix_derived(img):
    """Keep the bytes the official tool derives in step: POV copy and USB button count."""
    img[POV_COPY] = img[POV_ADDR]
    img[BTN_TOTAL] = expected_button_total(img)
# Hardware boards ("Sticks (Shift registers)"): 4 x 3 bytes at 0x2C4:
# 1 << port, board type id, 0x80 | button bytes. Read-only.
HW_BASE, HW_COUNT = 0x2C4, 4

def decode_shift_pov(img):
    shift0 = dict(led=img[SHIFT0_LED], colour=img[SHIFT0_COL])
    pov = [POV_MODES[(img[POV_ADDR] >> (2 * i)) & 3] for i in range(4)]
    hw = []
    for i in range(HW_COUNT):
        a, t, c = img[HW_BASE + 3 * i: HW_BASE + 3 * i + 3]
        port = a.bit_length() - 1 if a else None
        hw.append(dict(n=i + 1, port=port, type=t, bytes=c & 0x7F, raw=bytes((a, t, c))))
    return shift0, pov, img[BTN_TOTAL], hw

# --- Layout registry ------------------------------------------------------------
# The firmware decides where each setting lives. Every address in this file is layout
# 'v1'. Which firmware uses which layout is data, not code: tools/compat.json (shipped)
# and ~/.config/vpc-linux/compat.json (written by vpc-selftest on this machine).
#   verified     : profile cross-check + a captured official save reproduced byte for byte
#   tested       : vpc-selftest passed on this device (structure checks + test write whose
#                  effects the device reported over USB, then restored)
#   failed       : vpc-selftest found a difference. Read-only.
# With no record the status comes from the structure checks (self_check):
#   candidate    : every check agrees with layout v1. Read-only until vpc-selftest passes.
#   incompatible : a check fails; the layout has probably moved. Read-only.
LAYOUTS = {
    'v1': 'config map in analysis/protocol.md (axes 0x11B, buttons 0x01B/0x09B, LEDs page 2, ...)',
}
WRITABLE = ('verified', 'tested')
COMPAT_FILE = os.environ.get('VPC_COMPAT_FILE') or os.path.join(os.path.dirname(os.path.realpath(__file__)), 'compat.json')

def local_compat_file():
    base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, 'vpc-linux', 'compat.json')

def _records(path):
    try:
        with open(path) as f:
            return json.load(f).get('firmware', [])
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        raise ValueError(f'cannot read {path}: {e}')

def firmware_of(name):
    """'VIRPIL Controls 20260105 R-VPC CDT-AEROMAX' -> '20260105' (None if not that form)."""
    m = re.match(r'VIRPIL Controls (\d{8})\b', name or '')
    return m.group(1) if m else None

def firmware_key(name):
    return firmware_of(name) or (name or '?')

def find_record(name, pid=None):
    """-> (record, 'shipped' or 'local') or (None, None). A shipped record wins; of local
    records for this firmware and product, the newest wins."""
    fw = firmware_key(name)
    def match(r): return r.get('firmware') == fw and r.get('pid') in (None, f'{pid:04x}' if pid is not None else None)
    for r in _records(COMPAT_FILE):
        if match(r): return r, 'shipped'
    local = [r for r in _records(local_compat_file()) if match(r)]
    return (local[-1], 'local') if local else (None, None)

def layout_for(name, pid=None):
    """-> (firmware, layout or None, status, evidence). Status 'unknown' = no record
    (assess() turns that into candidate/incompatible)."""
    fw = firmware_key(name)
    r, src = find_record(name, pid)
    if not r:
        return fw, None, 'unknown', 'no record in compat.json'
    layout = r.get('layout') if r.get('layout') in LAYOUTS else None
    status = r.get('status', 'unknown')
    if r.get('layout') and not layout:
        status = f"needs layout {r['layout']}"
    ev = r.get('evidence', '') + (' (this machine)' if src == 'local' else '')
    return fw, layout if status in WRITABLE + ('failed',) else None, status, ev

def assess(name, pid, img, pages, desc):
    """Compatibility of a device: {'firmware','layout','status','evidence','checks'}.
    An unrecorded firmware whose image passes every check is a 'candidate' for layout v1."""
    fw, layout, status, ev = layout_for(name, pid)
    checks = self_check(img, pages, pid, name, desc)
    bad = [c for c, ok, _ in checks if ok is False]
    if status == 'unknown':
        status = 'incompatible' if bad else 'candidate'
        layout = None if bad else 'v1'
        ev = (f'{len(bad)} structure check(s) fail' if bad else
              'every structure check agrees with layout v1; run vpc-selftest to allow writes')
    return dict(firmware=fw, layout=layout, status=status, evidence=ev, checks=checks)

def require_writable(name, pid=None):
    """Raise ValueError unless the device's firmware is verified or self-tested."""
    fw, layout, status, _ = layout_for(name, pid)
    if status not in WRITABLE or not layout:
        hint = ('run vpc-selftest --pid {:04x} to test it'.format(pid) if pid is not None and status == 'unknown'
                else 'see README: New firmware')
        raise ValueError(f'firmware {fw} is not verified or tested for this device (status: {status}); '
                         f'read-only until checked: {hint}')
    return layout

def record_local(rec):
    """Append a vpc-selftest record to the local compat file."""
    path = local_compat_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    recs = _records(path)
    recs.append(rec)
    with open(path + '.tmp', 'w') as f:
        json.dump({'format': 'vpc-compat/1', 'firmware': recs}, f, indent=1)
        f.write('\n')
    os.replace(path + '.tmp', path)
    return path

# --- What the device declares over USB (joystick interface report descriptor) ----
def joystick_descriptor(config_hidraw):
    """Find the joystick interface next to a config interface and summarise its HID
    report descriptor: {'buttons': n, 'axes': n, 'hats': n} (None if not found)."""
    node = os.path.basename(config_hidraw)
    hid = os.path.realpath(f'/sys/class/hidraw/{node}/device')          # .../<usbif>/<hid>
    usb_dev = os.path.dirname(os.path.dirname(hid))
    for d in sorted(glob.glob(os.path.join(usb_dev, '*:*.*', '*:*:*.*'))):
        if os.path.realpath(d) == hid: continue
        try:
            desc = open(os.path.join(d, 'report_descriptor'), 'rb').read()
        except OSError:
            continue
        s = parse_report_descriptor(desc)
        if s['buttons'] or s['axes'] or s['hats']:
            return s
    return None

def parse_report_descriptor(d):
    page = 0; usages = []; umin = umax = None; count = 0
    out = dict(buttons=0, axes=0, hats=0)
    i = 0
    while i < len(d):
        b = d[i]
        if b == 0xFE:                                   # long item
            i += 3 + d[i + 1]; continue
        size = (0, 1, 2, 4)[b & 3]; tag = b & 0xFC
        val = int.from_bytes(d[i + 1:i + 1 + size], 'little'); i += 1 + size
        if tag == 0x04: page = val                      # usage page (global)
        elif tag == 0x94: count = val                   # report count (global)
        elif tag == 0x08: usages.append((page, val) if size < 4 else (val >> 16, val & 0xFFFF))
        elif tag == 0x18: umin = val
        elif tag == 0x28: umax = val
        elif tag == 0x80:                               # Input main item
            if not val & 1:                             # not constant padding
                if page == 9 or any(p == 9 for p, _ in usages):
                    # the report always carries 128 button bits; the declared buttons are
                    # usages 1..Usage Maximum (or the explicit usage list)
                    out['buttons'] += umax if umax is not None else (len(usages) or count)
                else:
                    us = [u for p, u in usages if p == 1]
                    if umin is not None and umax is not None and page == 1:
                        us += list(range(umin, umax + 1))
                    out['axes'] += sum(1 for u in us[:count] if 0x30 <= u <= 0x38)
                    out['hats'] += sum(1 for u in us[:count] if u == 0x39)
            usages = []; umin = umax = None
        elif tag in (0x90, 0xB0, 0xA0, 0xC0):          # output / feature / collection: reset locals
            usages = []; umin = umax = None
    return out

# --- Self-checks: does the config agree with what the device says independently? --
def self_check(img, pages, pid, usb_name, desc):
    """-> list of (check, ok or None if not applicable, detail)."""
    res = []
    res.append(('USB VID:PID stored at 0x30F', u16(img, 0x30F) == VID and u16(img, 0x311) == pid,
                f'{u16(img, 0x30F):04x}:{u16(img, 0x311):04x}'))
    stored = bytes(img[0x313:0x331]).split(b'\0', 1)[0].decode('ascii', 'replace')
    res.append(('product name stored at 0x313 is in the USB name', bool(stored) and stored.split(' ', 1)[-1] in usb_name,
                repr(stored)))
    res.append(('calibration/LED page CRCs', all(cal_page_crc_ok(p) for p in pages),
                ' '.join('ok' if cal_page_crc_ok(p) else 'BAD' for p in pages)))
    res.append(('unused area 0x340-0x3DF blank', all(b == 0xFF for b in img[0x340:0x3E0]), ''))
    btn = decode_buttons(img)
    res.append(('button map and modes in range',
                all(b['physical'] <= 128 and b['mode'] < len(BUTTON_MODES) and b['shift'] <= 6 for b in btn), ''))
    res += structure_checks(img, pages)
    if desc:
        res.append(('button count at 0x33E = USB descriptor buttons', img[BTN_TOTAL] == desc['buttons'],
                    f'{img[BTN_TOTAL]} vs {desc["buttons"]}'))
        used_axes = sum(1 for i in range(AXIS_COUNT) if img[AXIS_REC_BASE + AXIS_REC_LEN * i])
        res.append(('used axis records = USB descriptor axes', used_axes == desc['axes'],
                    f'{used_axes} vs {desc["axes"]}'))
        povs = sum(1 for i in range(4) if (img[POV_ADDR] >> 2 * i) & 3)
        res.append(('POVs set = USB descriptor hats', povs == desc['hats'], f'{povs} vs {desc["hats"]}'))
    else:
        res.append(('USB descriptor comparison', None, 'joystick interface not found'))
    return res

def structure_checks(img, pages):
    """Checks that every setting in layout v1 holds a value it can hold. On a firmware
    that moved its settings these land on other data and fail. -> [(check, ok, detail)]"""
    res = []
    recs = [img[AXIS_REC_BASE + AXIS_REC_LEN * i: AXIS_REC_BASE + AXIS_REC_LEN * (i + 1)] for i in range(AXIS_COUNT)]
    used = [r for r in recs if r[0]]
    nums = [r[0] for r in used]
    res.append(('axis records: axis numbers 0-8, no duplicates',
                all(n <= 8 for n in (r[0] for r in recs)) and len(set(nums)) == len(nums), ' '.join(map(str, nums))))
    res.append(('axis records: known sensor, curve 0-4, deadzones 0-15',
                all(r[1] in SOURCES and r[5] <= 4 and r[3] in (0, 0x40) for r in used)
                and all(not any(r[1:]) for r in recs if not r[0]),
                'unused records blank' if all(not any(r[1:]) for r in recs if not r[0]) else 'unused record not blank'))
    curves = decode_curves(img)
    res.append(('curves at 0x200: points 0-100, rows 1-3 end 00',      # row 4 ends at the POV copy
                all(0 <= v <= 100 for row in curves for v in row)
                and all(img[0x200 + 12 * i + 11] == 0 for i in range(3)), ''))
    ind = decode_indication(img)
    res.append(('LED indication: type OFF/ON/TGL, LED tag 0-100',
                all(not s['type'].endswith('?') and s['led'] <= 100 for s in ind)
                and img[SHIFT0_LED] <= 100 and img[SHIFT0_COL] <= 63, ''))
    enc, tgl, hats, tm = decode_extras(img)
    res.append(('encoders/toggles/hats: modes and buttons in range',
                all(e['mode'] < len(ENC_MODES) and e['a'] <= 128 and e['b'] <= 128 for e in enc)
                and all(t['a'] <= 128 and t['b'] <= 128 for t in tgl)
                and all(h['mode'] < len(ALPS_MODES) and all(h[d] <= 128 for d in ALPS_DIRS) for h in hats), ''))
    res.append(('timers in range', tm['button'] < len(DELAY_MS) and tm['encoder'] < len(DELAY_MS)
                and tm['long'] < len(LONG_MS), f"{tm['button']}/{tm['encoder']}/{tm['long']}"))
    res.append(('POV at 0x33F = copy at 0x22F', img[POV_ADDR] == img[POV_COPY],
                f'{img[POV_ADDR]:02x} {img[POV_COPY]:02x}'))
    res.append(('button count at 0x33E = highest button - POV buttons', img[BTN_TOTAL] == expected_button_total(img),
                f'{img[BTN_TOTAL]} vs {expected_button_total(img)}'))
    res.append(('LED colours on page 2 are 0-63', all(c <= 63 for c in pages[LED_PAGE][:100]), ''))
    groups = cal_groups(pages[1])
    def cal_ok(g, centred):
        lo, hi = sorted((g['BEG'], g['END']))
        # uncentred axes: LOW/HGH unused (0 from Linux, leftovers from the official tool)
        mid_ok = lo <= g['LOW'] <= hi and g['HGH'] == g['LOW'] if centred else True
        return g['BEG'] != g['END'] and mid_ok and g['flag'] < 8
    res.append(('calibration: used axes have BEG != END, centred ones LOW = HGH between them',
                all(cal_ok(g, recs[i][3] & 0x40) for i, g in enumerate(groups) if recs[i][0]), ''))
    return res

# --- Linux joystick event node (used by vpc-selftest to see axis values) ------------
EV_ABS = 0x03
def _evioc(nr, size): return (2 << 30) | (size << 16) | (ord('E') << 8) | nr

def event_axes(pid, serial=None):
    """Current axis values of the device's joystick event node:
    {abs_code: (value, min, max)} for ABS_X..ABS_RUDDER (0-7), or None if not found."""
    import struct
    for path in sorted(glob.glob('/dev/input/event*')):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            ident = bytearray(8); fcntl.ioctl(fd, _evioc(0x02, 8), ident)
            _bus, vid, prod, _ver = struct.unpack('HHHH', ident)
            if vid != VID or prod != pid: continue
            if serial:
                uniq = bytearray(64)
                try:
                    fcntl.ioctl(fd, _evioc(0x08, 64), uniq)
                    if uniq.split(b'\0', 1)[0].decode(errors='replace') not in ('', serial): continue
                except OSError:
                    pass
            bits = bytearray(8); fcntl.ioctl(fd, _evioc(0x20 + EV_ABS, 8), bits)
            codes = [c for c in range(8) if bits[0] >> c & 1]
            if not codes: continue
            out = {}
            for c in codes:
                info = bytearray(24); fcntl.ioctl(fd, _evioc(0x40 + c, 24), info)
                v, lo, hi = struct.unpack('iii', info[:12])
                out[c] = (v, lo, hi)
            return out
        finally:
            os.close(fd)
    return None

# --- hidraw node budget -------------------------------------------------------------
# Linux has 64 hidraw numbers (HIDRAW_MAX_DEVICES). A number stays taken while any
# process holds the node open, even after its device is gone. Wine's winedevice.exe
# keeps every VIRPIL node it saw open, so each save (the device restarts) can leak
# numbers until a device comes back without its config interface (seen 2026-11-27:
# panel back with only its joystick node).
HIDRAW_MAX = 64

def hidraw_usage():
    """-> (free numbers, {pid: (name, live handles, handles to removed nodes)}).
    Only processes of this user are visible; the count is a lower bound."""
    live = {int(n[6:]) for n in os.listdir('/sys/class/hidraw') if n.startswith('hidraw')}
    gone, holders = set(), {}
    for p in glob.glob('/proc/[0-9]*'):
        try:
            fds = os.listdir(f'{p}/fd')
        except OSError:
            continue
        n_live = n_gone = 0
        for fd in fds:
            try:
                t = os.readlink(f'{p}/fd/{fd}')
            except OSError:
                continue
            m = re.fullmatch(r'/dev/hidraw(\d+)( \(deleted\))?', t)
            if not m: continue
            if m.group(2):
                gone.add(int(m.group(1))); n_gone += 1
            else:
                n_live += 1
        if n_live or n_gone:
            try:
                comm = open(f'{p}/comm').read().strip()
            except OSError:
                comm = '?'
            holders[int(p[6:])] = (comm, n_live, n_gone)
    return HIDRAW_MAX - len(live | gone), holders

def hidraw_problem(need=4):
    """A message if a device restart could come back without its config node, else None."""
    free, holders = hidraw_usage()
    leak = {pid: h for pid, h in holders.items() if h[2]}
    if free >= need:
        return None
    who = ', '.join(f'{c} (pid {pid}, {g} removed nodes held)' for pid, (c, _, g) in leak.items()) or 'unknown'
    return (f'only {free} of {HIDRAW_MAX} Linux hidraw numbers are free; a device restarted by a save may '
            f'come back without its config interface. Held by: {who}. Close that program '
            f'(for Wine: quit its apps, or `wineserver -k` in its prefix) and try again.')
