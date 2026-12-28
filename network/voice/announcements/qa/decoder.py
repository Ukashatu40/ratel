"""Decode octet-aligned AMR RTP received at the synthetic phone only."""

import array
import ctypes as C
import math
import struct


class Decoder:
    def __init__(self, codec):
        wb = codec == "AMR-WB"
        self.pt = 104 if wb else 102
        self.rate = 16000 if wb else 8000
        self.n = self.rate // 50
        self.lib = C.CDLL("libopencore-amrwb.so.0" if wb else "libopencore-amrnb.so.0")
        prefix = "D_IF_" if wb else "Decoder_Interface_"
        ini = getattr(self.lib, prefix + "init")
        ini.restype = C.c_void_p
        self.state = ini()
        assert self.state
        self.decode = getattr(self.lib, prefix + ("decode" if wb else "Decode"))
        self.decode.argtypes = (C.c_void_p, C.c_char_p, C.POINTER(C.c_int16), C.c_int)
        self.decode.restype = None
        self.end = getattr(self.lib, prefix + "exit")
        self.end.argtypes = (C.c_void_p,)
        self.end.restype = None
        self.seq = None
        self.lost = 0

    def read(self, pkt):
        assert pkt[0] == 128 and pkt[1] & 127 == self.pt and len(pkt) > 14
        seq = struct.unpack("!H", pkt[2:4])[0]
        if self.seq is not None and (seq - self.seq) % 65536 != 1:
            self.lost += 1
        self.seq = seq
        assert not pkt[13] & 128, "multiple AMR frames"
        out = (C.c_int16 * self.n)()
        self.decode(self.state, pkt[13:], out, 0)
        return bytes(out)

    def close(self):
        self.end(self.state)


def strength(block, hz):
    samples = array.array("h", block)
    step = math.tau * hz / (50 * len(samples))
    return round(
        2
        * abs(
            sum(v * complex(math.cos(i * step), math.sin(i * step)) for i, v in enumerate(samples))
        )
        / len(samples)
    )
