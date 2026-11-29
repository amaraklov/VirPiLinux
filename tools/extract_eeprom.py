#!/usr/bin/env python3
"""Rebuild the config-memory image from 'cmd 0x01' read responses in a hidlog
recording (last read of each block wins).  Usage: extract_eeprom.py LOG OUT.bin"""
import sys
img=bytearray(b'\xff'*1024); seen=set()
for l in open(sys.argv[1]):
    p=l.split(); t,pid,d,n,h=p[0],p[1],p[2],p[-2],p[-1]; b=bytes.fromhex(h)
    if d=='G' and b[0]==0x02 and b[1]==0x01:
        addr=b[2]|b[3]<<8; ln=b[4]
        img[addr:addr+ln]=b[5:5+ln]; seen.add((addr,ln))
end=max(a+l for a,l in seen)
open(sys.argv[2],'wb').write(img)
print(f'blocks read: {len(seen)}, covered 0x000-0x{end:03x} (+info block); wrote {sys.argv[2]}')
for a,l in sorted(seen): pass
