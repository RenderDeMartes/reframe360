import struct
from reframe360 import insv

MAGIC = b"8db42d694ccc418790edff439fe026bf"

def test_photo_records_are_read_back_to_front(tmp_path):
    meta, imu = b"meta", b"x" * 20
    body = imu + struct.pack("<HI", 0x300, len(imu)) + meta + struct.pack("<HI", 0x101, len(meta))
    tail = bytearray(72); tail[32:36] = struct.pack("<I", len(body) + 72); tail[40:] = MAGIC
    f = tmp_path / "a.insp"; f.write_bytes(b"jpeg" * 100 + body + tail)
    assert insv.records(str(f)) == {1: meta, 3: imu}
