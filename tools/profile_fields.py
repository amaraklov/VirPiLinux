#!/usr/bin/env python3
"""Flatten a VPC profile XML into 'Group/Name  Type  Data [Tag]' lines.
Usage: profile_fields.py FILE.XML [FILE2.XML]  (two files -> show only differences)"""
import sys, xml.etree.ElementTree as ET
def fields(p):
    out = {}
    def walk(e, path):
        for c in e:
            if 'Data' in c.attrib:
                out[f'{path}/{c.tag}'] = (c.get('Type', ''), c.get('Data'), c.get('Tag'))
            walk(c, f'{path}/{c.tag}' if 'Data' not in c.attrib else path)
    walk(ET.parse(p).getroot(), '')
    return out
a = fields(sys.argv[1])
if len(sys.argv) == 2:
    for k, (t, d, g) in a.items(): print(f'{k:60} {t:7} {d!r}' + (f' tag={g}' if g else ''))
    print(f'# {len(a)} fields', file=sys.stderr)
else:
    b = fields(sys.argv[2])
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k): print(f'{k:60} {a.get(k)} -> {b.get(k)}')
