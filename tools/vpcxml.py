"""vpcxml: convert a profile XML saved by the official VPC Configuration Tool into a
vpc-profile dict (see vpcsettings.export_profile), so it can be diffed and imported
with the same checks and write path.

Field mapping, all checked against devices with tools/check_profile*.py:
  AXES_TABLE rows P1..P8          -> axes (record position, axis = Name)
  CURVES grp_crv_N crv_eq_X_MM    -> curves (set N, point MM)
  BUTTONS_TABLE                   -> buttons (Physical, Mode, Shift)
  rgb/btn/typ_mode_1..5, _0       -> shift S1..S5, S0
  rgb/btn/typ_mode_09..16         -> indication slots 9..16
  enc_m/a/b_NN, tgl_a/b_NN        -> encoders, toggles
  alps_mod/cnt/upp/rgt/dwn/lft_N  -> hats
  pov_N, btn/enc/long_timer       -> POV, timers
  cnt_led_rgb_NN, sr_0N_led_MM    -> LED colours (Tag = LED number, Data = colour)
The XML has no firmware version and no hardware ID. The official tool's auto-saved
profiles sit in a folder named after the hardware ID (calibration page 0), which
is the only way to tie an XML's calibration to a physical device.
"""
import os, re, sys, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import vpclib as V
import vpcsettings as S

SOURCES = {v: k for k, v in V.SOURCES.items()}                  # 'VPC_Sens' -> 4
CURVE_TYPES = {'Disabled': 0, 'Curve set #1': 1, 'Curve set #2': 2, 'Curve set #3': 3,
               'Curve set #4': 4, 'Linearity set': 4}             # 'Linearity set' = 4 is inferred
# User settings in the official profile that these tools don't support. They are never
# imported (the device keeps its own values); import lists the ones not at their default.
# Identity / hardware-setup fields (dev_*, pfl_*, sr_0N_*, hw_b*, slave_id) are left out:
# they describe the device rather than a profile choice.
UNSUPPORTED = re.compile(r'(ab_|sf_|sleep_time|osi_rst|crv_typ_|joy_mode)')
DEFAULTISH = {'0', '---', '--', '----', '--------', 'OFF', 'false', '', 'Symmetrical', 'Normal', 'Logic (%)'}

def is_official_xml(path):
    try:
        with open(path, 'rb') as f:
            return b'<VIRPIL' in f.read(4096)
    except OSError:
        return False

def hardware_id_from_path(path):
    """Auto-saved profiles live in PROFILES/<hwid>/, i.e. 8-12-12 hex digits, 'XXXXXXXX-XXXXXXXXXXXX-XXXXXXXXXXXX'
    -> the 16-byte page-0 hardware ID as hex (8 little-endian words)."""
    folder = os.path.basename(os.path.dirname(os.path.abspath(path)))
    m = re.fullmatch(r'([0-9A-Fa-f]{8})-([0-9A-Fa-f]{12})-([0-9A-Fa-f]{12})', folder)
    if not m:
        return None
    words = [int(w, 16) for w in re.findall(r'.{4}', ''.join(m.groups()))]
    return b''.join(w.to_bytes(2, 'little') for w in words).hex()

def _pct(s):
    m = re.match(r'\d+', s or '')
    return int(m.group()) if m else 0          # 'OFF', '---', '----' -> 0

def _ms(s):
    return 0 if s.lower().startswith('no delay') else int(re.match(r'\d+', s).group())

def _table(root, section):
    t = root.find(section)
    if t is None or t.find('TABLE') is None or t.find('COL_CAPTION') is None:
        return []                       # e.g. a panel has no axis table
    cap = t.find('COL_CAPTION')
    n = int(t.find('TABLE').get('COLS'))
    cols = [cap.get(f'COL{i}') for i in range(n)]
    rows = []
    for r in t.findall('ROW'):
        rows.append({c: r.get(f'COL{i}') for i, c in enumerate(cols) if c})
        rows[-1]['_COL1'] = r.get('COL1')
    return rows

def xml_to_profile(path):
    root = ET.parse(path).getroot()
    if root.tag != 'VIRPIL':
        raise ValueError('not a VPC Configuration Tool profile')
    f = {e.get('Name'): e for e in root.iter() if e.get('Name')}
    data = lambda n, d=None: f[n].get('Data') if n in f else d
    tag = lambda n: int(f[n].get('Tag') or 0) if n in f else 0
    warnings = []

    # axes
    axes, cal = [], []
    for r in _table(root, 'AXES_TABLE'):
        num = r.get('Num') or ''
        if not re.fullmatch(r'P[1-8]', num) or r.get('Name') in (None, '---'):
            continue
        name = r['Name']
        centred = r.get('Calibration') == 'With center'
        smooth = r.get('Smooth')
        axes.append({
            'slot': num, 'axis': name, 'control': '',
            'invert': r.get('Inversion') == 'True',
            'smooth': smooth if smooth in V.SMOOTH.values() else f'xml {smooth}',
            'curve': CURVE_TYPES[r['Curve type']],
            'dz_beg': _pct(r['DZ BEG']), 'dz_low': _pct(r['DZ LOW']), 'dz_hgh': _pct(r['DZ HGH']),
            'dz_end': _pct(r['DZ END']), 'dz_dyn': int(r['DZ DYN']),
            'hardware': {'axis_number': V.AXIS_NAMES.index(name) + 1, 'source': SOURCES[r['Source']],
                         'port_byte': int(r['Sub.Port']) << 4 | int(r['Port']),
                         'centre_byte': 0x40 if centred else 0,
                         'log_low': int(r['Log.LOW']),
                         # the 20260723 tool writes HGH as 0 for centred axes; the device stores HGH = LOW
                         'log_hgh': int(r['Log.LOW']) if centred and r['Log.HGH'] == '0' else int(r['Log.HGH']),
                         'log_end': int(r['Log.END'])},
        })
        if 'Cal.BEG' in r and int(num[1:]) <= V.CAL_AXES:     # page 1 holds 7 groups; P8 has none
            low, hgh = int(r['Cal.LOW']), int(r['Cal.HGH'])
            if centred and hgh == 0:
                hgh = low        # the 20260723 tool writes HGH as 0; the device stores HGH = LOW
            off = r.get('Offset', '---')
            cal.append({'slot': num, 'BEG': int(r['Cal.BEG']), 'LOW': low, 'HGH': hgh,
                        'END': int(r['Cal.END']), 'offset_flag': int(m.group()) // 45 if (m := re.match(r'\d+', off)) else 0})

    # curves: grp_crv_N / crv_eq_<a..d>_<01..11>
    curves = []
    for n, letter in enumerate('abcd', 1):
        curves.append([int(data(f'crv_eq_{letter}_{m:02d}', 100)) for m in range(1, 12)])

    # buttons: the row position is the logical button. With POVs on, the tool labels the
    # first rows 'POV1 U/R/D/L' (those rows feed the POV) and numbers the rest from 1,
    # so the 'Button N' label can't be used.
    rows = [r for r in _table(root, 'BUTTONS_TABLE') if re.fullmatch(r'(Button \d+|POV\d \w+)', r.get('Logic') or '')]
    if 'dev_pid' not in f or not rows:
        raise ValueError('incomplete profile (no USB ID or no button table); the official tool can leave '
                         'one like this if a save fails')
    buttons = {}
    for L, r in enumerate(rows, 1):
        if r.get('Physical') in (None, '---', ''):
            continue
        buttons[str(L)] = {'phys': int(r['Physical']), 'mode': r['Mode'], 'shift': r['Shift'],
                           **({'pov_row': r['Logic']} if r['Logic'].startswith('POV') else {})}

    def led_ref(t):
        return '0' if t == 0 else V.led_tag_str(t)

    def slot(n):
        return {'button': int(data(f'btn_mode_{n}', 0)), 'type': data(f'typ_mode_{n}', 'OFF'),
                'led': led_ref(tag(f'rgb_mode_{n}')), 'colour': int(data(f'rgb_mode_{n}', 0))}
    shift = {'S0': {'led': led_ref(tag('rgb_mode_0')), 'colour': int(data('rgb_mode_0', 0))}}
    shift.update({f'S{n}': slot(str(n)) for n in range(1, 6) if f'btn_mode_{n}' in f})
    indication = {str(n): slot(f'{n:02d}') for n in range(9, 17) if f'btn_mode_{n:02d}' in f}

    encoders = [{'mode': data(f'enc_m_{n:02d}', '---'),
                 'a': int(data(f'enc_a_{n:02d}', 0)), 'b': int(data(f'enc_b_{n:02d}', 0))} for n in range(1, 9)]
    toggles = [{'a': int(data(f'tgl_a_{n:02d}', 0)), 'b': int(data(f'tgl_b_{n:02d}', 0))} for n in range(1, 13)]
    hats = [{'mode': data(f'alps_mod_{n}', '---'),
             'center': int(data(f'alps_cnt_{n}', 0)), 'up': int(data(f'alps_upp_{n}', 0)),
             'right': int(data(f'alps_rgt_{n}', 0)), 'down': int(data(f'alps_dwn_{n}', 0)),
             'left': int(data(f'alps_lft_{n}', 0))} for n in range(1, 9)]
    pov = [data(f'pov_{n}', 'OFF') for n in range(1, 5)]
    timers = {'button_ms': _ms(data('btn_timer', '100 ms')), 'encoder_ms': _ms(data('enc_timer', '100 ms')),
              'long_ms': _ms(data('long_timer', '96 ms'))}

    leds = {g: [0] * V.LEDS_PER_GROUP for g in V.LED_GROUPS}
    for n, e in f.items():
        if re.fullmatch(r'(cnt_led_rgb_\d+|sr_0\d_led_\d+)', n) and int(e.get('Tag') or 0):
            t = int(e.get('Tag'))
            for g, base in V.LED_GROUPS.items():
                if base < t <= base + V.LEDS_PER_GROUP:
                    leds[g][t - base - 1] = int(e.get('Data'))

    ignored = sorted(f'{n}={e.get("Data")}' for n, e in f.items()
                     if UNSUPPORTED.match(n) and e.get('Data') not in DEFAULTISH and e.get('Type') != 'Color')
    pid = (data('dev_pid') or '').lower()
    prof = {
        'format': S.PROFILE_FORMAT,
        'created': 'official tool profile',
        'device': {'name': data('dev_name'), 'pid': pid, 'firmware': None, 'layout': 'v1',
                   'serial': None, 'hardware_id': hardware_id_from_path(path),
                   'source': os.path.abspath(path)},
        'axes': axes, 'curves': curves, 'buttons': buttons, 'shift': shift, 'indication': indication,
        'encoders': encoders, 'toggles': toggles, 'hats': hats, 'pov': pov, 'timers': timers, 'leds': leds,
        'info': {'ignored_fields': ignored,
                 'note': 'converted from an official VPC profile; ignored_fields are settings these tools '
                         'do not support (import leaves them as they are on the device)'},
    }
    if cal:
        prof['calibration'] = cal
    return prof
