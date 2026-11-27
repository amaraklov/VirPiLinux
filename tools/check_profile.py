#!/usr/bin/env python3
"""Check our decoding against a VPC profile XML saved by the official tool.

Reads the live device (read-only), decodes axis records with vpclib, and
compares every decoded field with the same column of the profile's AXES_TABLE.
Usage: check_profile.py PROFILE.XML [--pid 44c4]
"""
import argparse, os, sys, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import vpclib as V

def axes_table(path):
    t = ET.parse(path).getroot().find('AXES_TABLE')
    cap = t.find('COL_CAPTION'); n = int(t.find('TABLE').get('COLS'))
    cols = [cap.get(f'COL{i}') for i in range(n)]
    return [dict(zip(cols, (row.get(f'COL{i}') for i in range(n)))) for row in t.findall('ROW')]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('profile'); ap.add_argument('--pid', type=lambda s: int(s, 16), default=0x44C4)
    a = ap.parse_args()
    dev = V.find(a.pid)
    if not dev: sys.exit('device not found')
    with V.Dev(dev[0]) as d:
        img = d.read_image()
        cal1 = d.read_cal_page(1)[1]
    ours = V.decode_axes(img, cal1)
    prof = {r['Num']: r for r in axes_table(a.profile)}
    ok = bad = hgh0 = 0
    for ax in ours:
        p = prof.get(ax['Num'])
        if not p: print(f'{ax["Num"]}: not in profile'); continue
        for k, v in ax.items():
            if k not in p: continue
            norm = lambda x: '---' if x and set(x) == {'-'} else x
            if norm(p[k]) == norm(v): ok += 1
            elif k in ('Cal.HGH', 'Log.HGH') and p[k] == '0' and ax['Calibration'] == 'With center':
                hgh0 += 1   # 20260723 tool writes HGH as 0 (device stores HGH = LOW)
            else:
                bad += 1
                print(f'  MISMATCH {ax["Num"]} {ax["Name"]:6} {k:12} decoded={v!r:14} profile={p[k]!r}')
        if ax['unknown_bytes']:
            print(f'  {ax["Num"]} undecoded non-zero bytes: ' +
                  ', '.join(f'+{k}={v:02x}' for k, v in ax['unknown_bytes'].items()))
    print(f'\n{ok} fields match, {bad} mismatches, {hgh0} HGH fields shown as 0 by the profile ({os.path.basename(a.profile)})')
    return 1 if bad else 0

if __name__ == '__main__':
    sys.exit(main())
