import struct

import made
from reframe360 import insv


def test_photo_records_are_read_back_to_front(tmp_path):
    meta, imu = b"meta", b"x" * 20
    f = tmp_path / "a.insp"
    f.write_bytes(b"jpeg" * 100 + made.trailer([(0x300, imu), (0x101, meta)]))
    assert insv.records(str(f)) == {1: meta, 3: imu}


def test_fields_of_every_type_come_back():
    b = made.field(1, 300) + made.field(2, 1.5) + made.field(3, b"abc") + struct.pack("<Bf", 4 << 3 | 5, 0.25)
    assert insv.fields(b) == [(1, 300), (2, 1.5), (3, b"abc"), (4, 0.25)]
