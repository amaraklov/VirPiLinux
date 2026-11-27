#!/usr/bin/env python3
"""Check button map, LED colours and LED indication against a profile XML (read-only).
Usage: check_profile_more.py PROFILE.XML --pid PID"""
import argparse, os, sys, re, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import vpclib as V

ap = argparse.ArgumentParser(); ap.add_argument('profile')
ap.add_argument('--pid', type=lambda s: int(s, 16), required=True); a = ap.parse_args()
root = ET.parse(a.profile).getroot()
with V.Dev(V.find(a.pid)[0]) as d:
    img = d.read_image(); leds = d.read_cal_page(V.LED_PAGE)[1]
ok = bad = 0
def cmp(what, mine, prof):
    global ok, bad
    if mine == prof: ok += 1
    else: bad += 1; print(f'  MISMATCH {what}: decoded={mine!r} profile={prof!r}')

for row, b in zip(root.find('BUTTONS_TABLE').findall('ROW'), V.decode_buttons(img)):
    if row.get('COL0') != f"Button {b['logical']}": continue
    unused = b['physical'] == 0
    cmp(f"Button {b['logical']} physical", '---' if unused else f"{b['physical']:03d}", row.get('COL1'))
    if unused: continue
    cmp(f"Button {b['logical']} mode", V.button_mode_str(b['mode']), row.get('COL2'))
    cmp(f"Button {b['logical']} shift", V.shift_str(b['shift']), row.get('COL3'))

fields = {e.get('Name'): e for e in root.iter() if e.get('Name')}
for name, e in fields.items():
    m = re.fullmatch(r'(?:cnt_led_rgb_|sr_0\d_led_)(\d+)', name)
    if m and e.get('Tag', '0') != '0':
        cmp(f'LED {name}', leds[int(e.get('Tag')) - 1], int(e.get('Data')))
for s in V.decode_indication(img):
    n = s['slot']; fmt = f'{n:02d}' if f'rgb_mode_{n:02d}' in fields else str(n)
    if f'rgb_mode_{fmt}' not in fields: continue
    cmp(f'indication {n} colour', s['colour'], int(fields[f'rgb_mode_{fmt}'].get('Data')))
    cmp(f'indication {n} LED', s['led'], int(fields[f'rgb_mode_{fmt}'].get('Tag')))
    cmp(f'indication {n} button', s['button'], int(fields[f'btn_mode_{fmt}'].get('Data')))
    cmp(f'indication {n} type', s['type'], fields[f'typ_mode_{fmt}'].get('Data'))
print(f'\n{ok} fields match, {bad} mismatches ({os.path.basename(a.profile)})')
