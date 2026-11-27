"""vpcsettings: named VIRPIL settings shared by vpc-write and vpc-profile.

apply_setting() turns one NAME=VALUE into config-image bytes (or LED page colours).
write_changes() is the one write path: diff, backup, save, verify after reconnect.
Profiles (export_profile / profile_settings) live here too.
"""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import vpclib as V

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BACKUP_DIR = os.path.join(ROOT, 'analysis', 'backups')

def _rng(name, v, lo, hi):
    if not lo <= v <= hi: raise ValueError(f'{name} must be {lo}-{hi}, got {v}')
    return v

def apply_setting(img, key, val, leds=None):
    """Apply one NAME=VALUE setting to the config image; LED colours (stored in
    calibration page 2) go into leds as {tag: colour}."""
    k = key.strip()
    if k.lower() == 'x-deadzone': k = 'X.dz'
    if k.lower() == 'curve1-p1': k = 'curve1.p1'
    obj, _, field = k.partition('.')
    field = field.lower()
    if obj.lower().startswith('curve') and field.startswith('p'):
        n = _rng('curve set', int(obj[5:]), 1, 4)
        m = _rng('curve point', int(field[1:]), 1, 11)
        img[0x200 + 12 * (n - 1) + (m - 1)] = _rng(k, int(val), 0, 100)
        return
    o = obj.lower()
    if o == 'shift0':
        if field == 'led':
            if val.strip() == '0': img[V.SHIFT0_LED] = 0
            else:
                g, _, n = val.strip().lower().partition('.led'); img[V.SHIFT0_LED] = V.led_tag(g, int(n))
        elif field in ('colour', 'color'):
            img[V.SHIFT0_COL] = V.colour_parse(val)
        else:
            raise ValueError('shift0 fields are led and colour')
        return
    if o.startswith('shift') and o[5:].isdigit():
        n = _rng('shift layer', int(o[5:]), 1, 5)
        return apply_setting(img, f'ind{n}.{field}', val, leds)
    if o.startswith('pov') and o[3:].isdigit():
        n = _rng('POV number', int(o[3:]), 1, 4) - 1
        if field not in ('', 'mode'): raise ValueError('use povN=MODE')
        m = V.name_index(V.POV_MODES, val, k)
        img[V.POV_ADDR] = (img[V.POV_ADDR] & ~(3 << 2 * n) & 0xFF) | m << 2 * n
        return
    if o == 'timer':
        if field in ('button', 'encoder'):
            v = V.ms_index(V.DELAY_MS, val, k); t = img[V.TIMER_ADDR]
            img[V.TIMER_ADDR] = (v << 4 | t & 0x0F) if field == 'button' else (t & 0xF0 | v)
        elif field == 'long':
            img[V.LONG_ADDR] = V.ms_index(V.LONG_MS, val, k)
        else:
            raise ValueError(f'unknown timer {field!r}; use button, encoder or long')
        return
    for prefix, base, count, size, fields in (
            ('enc', V.ENC_BASE, V.ENC_COUNT, 3, ['mode', 'a', 'b']),
            ('tgl', V.TGL_BASE, V.TGL_COUNT, 2, ['a', 'b']),
            ('hat', V.ALPS_BASE, V.ALPS_COUNT, 6, ['mode'] + V.ALPS_DIRS)):
        if o.startswith(prefix) and o[len(prefix):].isdigit():
            n = _rng(f'{prefix} number', int(o[len(prefix):]), 1, count)
            if field not in fields: raise ValueError(f'{prefix} fields are {fields}')
            addr = base + size * (n - 1) + fields.index(field)
            if field == 'mode':
                img[addr] = V.name_index(V.ENC_MODES if prefix == 'enc' else V.ALPS_MODES, val, k)
            else:
                img[addr] = _rng(k, int(val), 0, 128)
            return
    if obj.lower().startswith('b') and obj[1:].isdigit():
        L = _rng('logical button', int(obj[1:]), 1, V.BTN_COUNT)
        a = V.BTN_MODE + L
        if field == 'phys':
            img[V.BTN_PHYS + L] = _rng(k, int(val), 0, 128)
        elif field == 'mode':
            img[a] = (img[a] & 0xE0) | V.button_mode_parse(val)
        elif field == 'shift':
            img[a] = (img[a] & 0x1F) | V.shift_parse(val) << 5
        else:
            raise ValueError(f'unknown button field {field!r} in {key!r}')
        return
    if obj.lower() in V.LED_GROUPS:
        if leds is None: raise ValueError('LED colours are not supported here')
        g = obj.lower(); c = V.colour_parse(val)
        if field == 'all':
            for n in range(1, V.LEDS_PER_GROUP + 1): leds[V.led_tag(g, n)] = c
        elif field.startswith('led'):
            leds[V.led_tag(g, int(field[3:]))] = c
        else:
            raise ValueError(f'unknown LED field {field!r} in {key!r}')
        return
    if obj.lower().startswith('ind'):
        i = _rng('indication slot', int(obj[3:]), 1, V.IND_SLOTS) - 1
        if field in ('on', 'type'):
            t = {'0': 0, '1': V.IND_ON, 'off': 0, 'on': V.IND_ON, 'tgl': V.IND_TGL}.get(val.strip().lower())
            if t is None: raise ValueError(f'{k} must be off, on or tgl')
            img[V.IND_COL + i] = (img[V.IND_COL + i] & 0x3F) | t
        elif field == 'button':
            img[V.IND_BTN + i] = _rng(k, int(val), 0, 255)
        elif field in ('colour', 'color'):
            img[V.IND_COL + i] = (img[V.IND_COL + i] & 0xC0) | V.colour_parse(val)
        elif field == 'led':
            if val.strip() == '0':
                img[V.IND_LED + i] = 0
            else:
                g, _, n = val.strip().lower().partition('.led')
                img[V.IND_LED + i] = V.led_tag(g, int(n))
        else:
            raise ValueError(f'unknown indication field {field!r} in {key!r}')
        return
    names = {n.lower(): i + 1 for i, n in enumerate(V.AXIS_NAMES)}
    if obj.lower() not in names:
        raise ValueError(f'unknown axis or setting {key!r}')
    # find the record that drives this HID axis (record byte +0), not the Nth record
    recs = [V.AXIS_REC_BASE + V.AXIS_REC_LEN * i for i in range(V.AXIS_COUNT)]
    match = [a for a in recs if img[a] == names[obj.lower()]]
    if len(match) != 1:
        raise ValueError(f'no single axis record drives {obj} on this device')
    r = match[0]
    if field == 'invert':
        on = _rng(k, int(val), 0, 1)
        img[r + 4] = (img[r + 4] & 0x7F) | (0x80 if on else 0)
    elif field == 'smooth':
        codes = {v: c for c, v in V.SMOOTH.items()}
        if val not in codes: raise ValueError(f'{k} must be one of {sorted(codes)}')
        img[r + 4] = (img[r + 4] & 0x80) | codes[val]
    elif field == 'curve':
        img[r + 5] = _rng(k, int(val), 0, 4)
    elif field in ('dz-beg', 'dz-low', 'dz-hgh', 'dz-end', 'dz'):
        v = _rng(k, int(val), 0, 15)
        if field in ('dz-low', 'dz'): img[r + 9] = (v << 4) | (img[r + 9] & 0x0F)
        if field in ('dz-hgh', 'dz'): img[r + 10] = (v << 4) | (img[r + 10] & 0x0F)
        if field == 'dz-beg': img[r + 9] = (img[r + 9] & 0xF0) | v
        if field == 'dz-end': img[r + 10] = (img[r + 10] & 0xF0) | v
    elif field == 'dz-dyn':
        img[r + 11] = _rng(k, int(val), 0, 255)
    else:
        raise ValueError(f'unknown field {field!r} in {key!r}')


DERIVED_KEYS = re.compile(r'(pov\d+|b\d+\.phys)\b')

def apply_settings(img, settings):
    """Apply [(key, value)] to img; returns {tag: colour} LED changes. Keeps derived bytes in step."""
    leds = {}
    for k, v in settings:
        apply_setting(img, k, str(v).strip(), leds)
    if any(DERIVED_KEYS.match(k.strip().lower()) for k, _ in settings):
        V.fix_derived(img)
    return leds

def write_changes(path, pid, serial, cur, cal, new, leds=None, new_pages=None, yes=False, tag='write'):
    """Show the difference between the device (cur, cal) and the target (new image + LED colours
    or whole new pages), then, with yes=True, back up, save, and verify after reconnect.
    Returns a process exit code."""
    new_cal = list(cal)
    if new_pages is not None:
        new_cal = list(new_pages)
    led_diff = {t: c for t, c in (leds or {}).items() if new_cal[V.LED_PAGE][t - 1] != c}
    if led_diff:
        try:
            new_cal[V.LED_PAGE] = V.led_page_with(new_cal[V.LED_PAGE], led_diff)
        except ValueError as e:
            print(f'Refusing: {e}', file=sys.stderr); return 1
    diff = [i for i in range(V.WRITE_END) if new[i] != cur[i] and i not in V.DEVICE_MANAGED]
    page_diff = [p for p in (1, 2) if new_cal[p] != cal[p]]
    print('\nChanges:' if diff or page_diff else '\nNo changes needed.')
    for i in diff:
        print(f'  0x{i:03x}: {cur[i]:02x} -> {new[i]:02x}')
    for t in range(1, 101):
        if new_cal[V.LED_PAGE][t - 1] != cal[V.LED_PAGE][t - 1]:
            print(f'  LED {V.led_tag_str(t):11s} {V.colour_str(cal[V.LED_PAGE][t - 1])} -> {V.colour_str(new_cal[V.LED_PAGE][t - 1])}')
    if 1 in page_diff:
        old_g, new_g = V.cal_groups(cal[1]), V.cal_groups(new_cal[1])
        for i in range(V.CAL_AXES):
            if old_g[i] != new_g[i]:
                o, n = old_g[i], new_g[i]
                print(f'  calibration P{i + 1}: {o["BEG"]}/{o["LOW"]}/{o["END"]} flag {o["flag"]} -> '
                      f'{n["BEG"]}/{n["LOW"]}/{n["END"]} flag {n["flag"]}')
    if not diff and not page_diff: return 0
    if not yes:
        print('\nDry run: nothing written. Add --yes to write.')
        return 0
    prob = V.hidraw_problem()
    if prob:
        print(f'Refusing: {prob}', file=sys.stderr); return 1
    for p in (1, 2):
        if not V.cal_page_crc_ok(new_cal[p]):
            print(f'Refusing: new page {p} fails its CRC', file=sys.stderr); return 1

    os.makedirs(BACKUP_DIR, exist_ok=True)
    bk = os.path.join(BACKUP_DIR, f'{time.strftime("%Y%m%d-%H%M%S")}-{pid:04x}-before-{tag}.bin')
    open(bk, 'wb').write(cur)
    open(bk.replace('.bin', '-cal.bin'), 'wb').write(b''.join(cal))
    print(f'\nBackup saved: {bk}')

    print('Writing:')
    with V.Dev(path) as d:
        d.save_image(new, new_cal)

    print('Waiting for device to come back...')
    time.sleep(1.0)
    back = V.wait_for(pid, serial, timeout=15)
    if not back:
        free, _ = V.hidraw_usage()
        print('Device did not reappear within 15 s'
              + (f' (only {free} hidraw numbers free: it may be back without its config interface; '
                 'see vpc-dump --list)' if free < 2 else '')
              + f'. Unplug/replug it, then check with vpc-dump. Backup: {bk}', file=sys.stderr)
        return 2
    with V.Dev(back[0]) as d:
        after = d.read_image()
        cal_after = [d.read_cal_page(p)[1] for p in range(3)]
    bad = [i for i in range(V.MEM_READ_END) if i not in V.DEVICE_MANAGED and after[i] != new[i]]
    if bad:
        print('MISMATCH after reconnect at: ' + ', '.join(f'0x{i:03x}' for i in bad), file=sys.stderr)
        print(f'Restore with: vpc-write --pid {pid:04x} --restore {bk} --yes', file=sys.stderr)
        return 3
    cal_ok = cal_after[1] == new_cal[1] and cal_after[2] == new_cal[2]
    print(f'Verified after reconnect ({back[0]}): all changes stored, checksum now '
          f'{after[0]:02x} {after[1]:02x}; calibration/LED pages {"as expected" if cal_ok else "DIFFER, check vpc-dump"}.')
    if not cal_ok:
        print(f'Restore pages with: vpc-calibrate --pid {pid:04x} --restore-cal {bk.replace(".bin", "-cal.bin")} --yes',
              file=sys.stderr)
        return 3
    return 0

# --- Profiles -------------------------------------------------------------------
# A profile is JSON of named settings (not raw bytes), so it can be applied to any
# device whose layout is known. Import turns it back into apply_setting() keys.
PROFILE_FORMAT = 'vpc-profile/1'

def _led_ref(tag):
    s = V.led_tag_str(tag)
    return '0' if s == '-' else s

def export_profile(img, pages, pid, name, serial, with_calibration=False):
    fw, layout, status, _ = V.layout_for(name, pid)
    if not layout and status == 'unknown':
        # reading is harmless: allow a candidate (every structure check agrees with v1)
        if not any(ok is False for _, ok, _ in V.self_check(img, pages, pid, name, None)):
            layout, status = 'v1', 'candidate'
    if not layout:
        raise ValueError(f'firmware {fw} has no known layout (status: {status}); cannot export named settings')
    labels = V.CONTROL_LABELS.get(pid, [''] * 8)
    axes = []
    for i in range(V.AXIS_COUNT):
        a = V.AXIS_REC_BASE + V.AXIS_REC_LEN * i; r = img[a:a + V.AXIS_REC_LEN]
        if r[0] == 0:
            continue
        axes.append({
            'slot': f'P{i + 1}', 'axis': V.AXIS_NAMES[r[0] - 1], 'control': labels[i],
            'invert': bool(r[4] & 0x80), 'smooth': V.SMOOTH.get(r[4] & 0x7F, f'code {r[4] & 0x7F}'),
            'curve': r[5], 'dz_beg': r[9] & 0x0F, 'dz_low': r[9] >> 4, 'dz_hgh': r[10] >> 4,
            'dz_end': r[10] & 0x0F, 'dz_dyn': r[11],
            # wiring and logical range: checked on import, never written
            'hardware': {'axis_number': r[0], 'source': r[1], 'port_byte': r[2], 'centre_byte': r[3],
                         'log_low': r[13], 'log_hgh': r[14], 'log_end': r[15]},
        })
    labels_b = V.BUTTON_LABELS.get(pid, {})
    buttons = {str(b['logical']): {'phys': b['physical'], 'mode': V.button_mode_str(b['mode']),
                                    'shift': V.shift_str(b['shift']),
                                    **({'control': labels_b[b['logical']]} if b['logical'] in labels_b else {})}
               for b in V.decode_buttons(img) if b['physical'] or b['mode'] or b['shift']}
    ind = V.decode_indication(img)
    def slot(s): return {'button': s['button'], 'type': s['type'], 'led': _led_ref(s['led']), 'colour': s['colour']}
    s0, pov, total, hw = V.decode_shift_pov(img)
    enc, tgl, hats, tm = V.decode_extras(img)
    prof = {
        'format': PROFILE_FORMAT,
        'created': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'device': {'name': name, 'pid': f'{pid:04x}', 'firmware': fw, 'layout': layout,
                   'serial': serial, 'hardware_id': pages[0][:16].hex()},
        'axes': axes,
        'curves': V.decode_curves(img),
        'buttons': buttons,
        'shift': {'S0': {'led': _led_ref(s0['led']), 'colour': s0['colour']},
                  **{f'S{s["slot"]}': slot(s) for s in ind[:5]}},
        'indication': {str(s['slot']): slot(s) for s in ind[5:]},
        'encoders': [{'mode': V.ENC_MODES[e['mode']] if e['mode'] < len(V.ENC_MODES) else e['mode'],
                      'a': e['a'], 'b': e['b']} for e in enc],
        'toggles': [{'a': t['a'], 'b': t['b']} for t in tgl],
        'hats': [{'mode': V.ALPS_MODES[h['mode']] if h['mode'] < len(V.ALPS_MODES) else h['mode'],
                  **{d: h[d] for d in V.ALPS_DIRS}} for h in hats],
        'pov': pov,
        'timers': {'button_ms': V.DELAY_MS[tm['button']], 'encoder_ms': V.DELAY_MS[tm['encoder']],
                   'long_ms': V.LONG_MS[tm['long']]},
        'leds': {g: list(pages[V.LED_PAGE][base:base + V.LEDS_PER_GROUP]) for g, base in V.LED_GROUPS.items()},
        'info': {'usb_button_count': total, 'note': 'info is derived or hardware setup; never imported',
                 'hardware_boards': [{'port': h['port'], 'type': h['type'], 'bytes': h['bytes']}
                                     for h in hw if h['raw'] != b'\x00\x00\x80']},
    }
    if with_calibration:
        prof['calibration'] = [{'slot': f'P{i + 1}', **{k: g[k] for k in ('BEG', 'LOW', 'HGH', 'END')},
                                'offset_flag': g['flag']} for i, g in enumerate(V.cal_groups(pages[1]))]
    return prof

def profile_settings(prof):
    """Profile -> [(key, value)] for apply_settings(). Every slot is set, so the result
    reproduces the profile exactly (buttons not listed become unused)."""
    out = []
    for a in prof.get('axes', []):
        n = a['axis']
        out += [(f'{n}.invert', int(a['invert'])), (f'{n}.curve', a['curve']),
                (f'{n}.dz-beg', a['dz_beg']), (f'{n}.dz-low', a['dz_low']),
                (f'{n}.dz-hgh', a['dz_hgh']), (f'{n}.dz-end', a['dz_end']), (f'{n}.dz-dyn', a['dz_dyn'])]
        if a['smooth'] in V.SMOOTH.values():
            out.append((f'{n}.smooth', a['smooth']))
    for i, row in enumerate(prof.get('curves', []), 1):
        out += [(f'curve{i}.p{m}', v) for m, v in enumerate(row, 1)]
    if 'buttons' in prof:
        listed = prof['buttons']
        for L in range(1, V.BTN_COUNT + 1):
            b = listed.get(str(L), {'phys': 0, 'mode': 'Normal', 'shift': 'OFF'})
            out += [(f'b{L}.phys', b['phys']), (f'b{L}.mode', b['mode']), (f'b{L}.shift', b['shift'])]
    for k, s in prof.get('shift', {}).items():
        n = int(k[1:])
        if n == 0:
            out += [('shift0.led', s['led']), ('shift0.colour', s['colour'])]
        else:
            out += [(f'shift{n}.button', s['button']), (f'shift{n}.type', s['type']),
                    (f'shift{n}.led', s['led']), (f'shift{n}.colour', s['colour'])]
    for k, s in prof.get('indication', {}).items():
        out += [(f'ind{k}.button', s['button']), (f'ind{k}.type', s['type']),
                (f'ind{k}.led', s['led']), (f'ind{k}.colour', s['colour'])]
    for i, e in enumerate(prof.get('encoders', []), 1):
        out += [(f'enc{i}.mode', e['mode']), (f'enc{i}.a', e['a']), (f'enc{i}.b', e['b'])]
    for i, t in enumerate(prof.get('toggles', []), 1):
        out += [(f'tgl{i}.a', t['a']), (f'tgl{i}.b', t['b'])]
    for i, h in enumerate(prof.get('hats', []), 1):
        out += [(f'hat{i}.mode', h['mode'])] + [(f'hat{i}.{d}', h[d]) for d in V.ALPS_DIRS]
    for i, m in enumerate(prof.get('pov', []), 1):
        out.append((f'pov{i}', m))
    if 'timers' in prof:
        t = prof['timers']
        out += [('timer.button', t['button_ms']), ('timer.encoder', t['encoder_ms']), ('timer.long', t['long_ms'])]
    for g, cols in prof.get('leds', {}).items():
        out += [(f'{g}.led{n}', c) for n, c in enumerate(cols, 1)]
    return out

def profile_problems(prof, img, pages, pid, name, any_device=False, with_calibration=False):
    """Reasons a profile must not be imported onto this device (empty list = OK)."""
    p = []
    if prof.get('format') != PROFILE_FORMAT:
        p.append(f'not a {PROFILE_FORMAT} file')
    dev = prof.get('device', {})
    if dev.get('layout') not in V.LAYOUTS:
        p.append(f'profile layout {dev.get("layout")!r} is unknown')
    if not any_device and dev.get('pid') != f'{pid:04x}':
        p.append(f'profile is for {dev.get("name")} ({dev.get("pid")}), device is {pid:04x} (use --any-device)')
    for a in prof.get('axes', []):
        i = int(a['slot'][1:]) - 1
        r = img[V.AXIS_REC_BASE + V.AXIS_REC_LEN * i:][:16]
        hw = a['hardware']
        if (r[0], r[1], r[2], r[3]) != (hw['axis_number'], hw['source'], hw['port_byte'], hw['centre_byte']):
            p.append(f'axis {a["slot"]} ({a["axis"]}) is wired differently on this device')
    if with_calibration:
        if 'calibration' not in prof:
            p.append('profile has no calibration section')
        elif not dev.get('hardware_id'):
            p.append('profile does not say which physical device its calibration is from '
                     '(official XML: only profiles in the tool\'s PROFILES/<hardware-id>/ folder do)')
        elif dev.get('hardware_id') != pages[0][:16].hex():
            p.append('calibration is from a different physical device (hardware ID differs)')
    return p

def page1_from_profile(page1, cal):
    """Calibration page 1 with the profile's values (incl. offset flags), CRC recomputed."""
    if not V.cal_page_crc_ok(page1):
        raise ValueError('existing calibration page fails its CRC')
    p = bytearray(page1)
    for c in cal:
        i = int(c['slot'][1:]) - 1
        if not 0 <= i < V.CAL_AXES:
            raise ValueError(f'calibration slot {c["slot"]} does not exist (page 1 holds P1-P{V.CAL_AXES})')
        for off, k in ((0, 'BEG'), (2, 'LOW'), (4, 'HGH'), (6, 'END')):
            v = int(c[k]); assert 0 <= v <= 0xFFFF
            p[i * 9 + off] = v & 0xFF; p[i * 9 + off + 1] = v >> 8
        p[i * 9 + 8] = int(c['offset_flag'])
    return V.cal_page_fix_crc(p)

PARTIAL_SECTIONS = ('shift', 'indication')   # a profile may cover only some of these slots

def profile_diff(a, b, path=''):
    """Named differences from a (device) to b (profile); device/created/info ignored.
    In shift/indication, slots the profile doesn't mention are not differences;
    a button the profile doesn't list means 'unused', so that is a difference."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        keys = set(b) if path in PARTIAL_SECTIONS else set(a) | set(b)
        if not path and 'calibration' not in b: keys.discard('calibration')
        for k in sorted(keys, key=str):
            if not path and k in ('created', 'device', 'info', 'format'): continue
            if k in ('control', 'pov_row'): continue
            out += profile_diff(a.get(k), b.get(k), f'{path}.{k}' if path else str(k))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            out += profile_diff(x, y, f'{path}[{i + 1}]')
    elif a != b:
        out.append(f'{path}: {a!r} -> {b!r}')
    return out
