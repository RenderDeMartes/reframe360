"""Marks an MP4 as a 360 video, the way YouTube and other players expect it (Google's Spherical Video V1 tag)."""
import struct

UUID = bytes.fromhex("ffcc8263f8554a938814587a02521fdd")
XML = b"""<?xml version="1.0"?><rdf:SphericalVideo xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:GSpherical="http://ns.google.com/videos/1.0/spherical/"><GSpherical:Spherical>true</GSpherical:Spherical><GSpherical:Stitched>true</GSpherical:Stitched><GSpherical:StitchingSoftware>360 Reframer</GSpherical:StitchingSoftware><GSpherical:ProjectionType>equirectangular</GSpherical:ProjectionType></rdf:SphericalVideo>"""


def _boxes(data, start, end):
    """(position, size, type) of the boxes between two places."""
    while start + 8 <= end:
        size, kind = struct.unpack(">I4s", data[start:start + 8])
        if size < 8 or start + size > end:
            raise ValueError("unexpected MP4 layout")
        yield start, size, kind
        start += size


def mark(path):
    """Adds the tag to a finished MP4 whose index sits at its end (ffmpeg without +faststart)."""
    with open(path, "r+b") as f:
        f.seek(0, 2)
        end, at = f.tell(), 0
        while at < end:                              # the index can be anywhere in the file, but must be the last box
            f.seek(at)
            size, kind = struct.unpack(">I4s", f.read(8))
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
            if size < 8:
                raise ValueError("unexpected MP4 layout")
            if kind == b"moov":
                break
            at += size
        else:
            raise ValueError("no index in the MP4")
        if at + size != end:
            raise ValueError("the MP4 index is not at the end")
        f.seek(at)
        moov = bytearray(f.read(size))
        tag = struct.pack(">I4s", 24 + len(XML), b"uuid") + UUID + XML
        for start, length, kind in _boxes(moov, 8, len(moov)):
            if kind == b"trak" and b"vide" in moov[start:start + length]:
                moov[start + length:start + length] = tag
                moov[start:start + 4] = struct.pack(">I", length + len(tag))
                moov[0:4] = struct.pack(">I", len(moov))
                f.seek(at)
                f.write(moov)
                return
        raise ValueError("no video in the MP4")
