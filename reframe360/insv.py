"""Read the metadata trailer Insta360 cameras append to .insv/.lrv files (read-only)."""
import os
import struct

def records(path):
    out = {}
    with open(path, "rb") as f:
        f.seek(0, 2); n = f.tell()
        f.seek(n - 40); size = struct.unpack("<I", f.read(4))[0]
        f.seek(n - 32)
        if f.read(32) != b"8db42d694ccc418790edff439fe026bf":
            raise ValueError(f"The end of {os.path.basename(path)} is missing. Copy the file from the memory card again.")
        # videos end with an index of all records; photos only chain them back to front
        f.seek(n - 78); first, s0 = struct.unpack("<HI", f.read(6))
        if first != 0:
            pos = 78
            while pos < size:
                f.seek(n - pos); t, s = struct.unpack("<HI", f.read(6)); f.seek(n - pos - s); out[t >> 8 if t != 0x101 else 1] = f.read(s); pos += s + 6
            return out
        f.seek(n - 78 - 250); idx = f.read(250)
        for i in range(0, 250, 10):
            t, v, s, o = struct.unpack("<BBII", idx[i:i + 10])
            if s:
                f.seek(n - size + o); out[t] = f.read(s)
    return out

def fields(b):
    i = 0; res = []
    def varint():
        nonlocal i
        r = sh = 0
        while True:
            c = b[i]; i += 1; r |= (c & 127) << sh; sh += 7
            if c < 128: return r
    while i < len(b):
        k = varint(); fn, wt = k >> 3, k & 7
        if wt == 0: val = varint()
        elif wt == 1: val = struct.unpack("<d", b[i:i + 8])[0]; i += 8
        elif wt == 5: val = struct.unpack("<f", b[i:i + 4])[0]; i += 4
        elif wt == 2: l = varint(); val = b[i:i + l]; i += l
        else: raise ValueError(wt)
        res.append((fn, val))
    return res
