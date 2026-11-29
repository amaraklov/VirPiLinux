#!/usr/bin/env python3
"""Pretty-print a hidlog recording: relative time, direction, report id, bytes
with trailing zeros trimmed.  Collapses runs of identical lines.
Usage: hidview.py LOG [--raw] [--filter HEXPREFIX]"""
import sys
args=sys.argv[1:]; raw='--raw' in args
flt=None
if '--filter' in args: flt=args[args.index('--filter')+1].lower()
path=[a for a in args if not a.startswith('--') and a!=flt][0]
rows=[]
for l in open(path):
    p=l.split(); t,pid,d,n,h=p[0],p[1],p[2],p[-2],p[-1]
    rows.append((float(t),d,h))
t0=rows[0][0]; prev=None; rep=0
def emit(r,count):
    t,d,h=r
    b=bytes.fromhex(h); body=b.rstrip(b'\0') if not raw else b
    s=' '.join(f'{x:02x}' for x in body[1:]) if len(body)>1 else ''
    arrow='->' if d=='S' else '<-'
    print(f'{t-t0:8.3f} {arrow} [{b[0]:02x}] len{len(b)-1:<3} {s}' + (f'   (x{count})' if count>1 else ''))
for r in rows:
    if flt and not r[2].startswith(flt): continue
    key=(r[1],r[2])
    if prev and key==(prev[1],prev[2]): rep+=1; continue
    if prev: emit(prev,rep)
    prev=r; rep=1
if prev: emit(prev,rep)
