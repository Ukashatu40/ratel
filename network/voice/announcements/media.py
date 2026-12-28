"""Small, bounded RTPengine NG client. Local control only. No database or billing calls."""

from __future__ import annotations

import asyncio
import secrets
import socket
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# The QA image is a flat read-only mount. In the tree audio lives apart from configs.
FILES = ROOT / "en" if (ROOT / "en").is_dir() else ROOT.parents[1] / "voice-prompts/en"
PROMPTS = ("unreachable", "busy", "no_answer", "invalid", "network", "airtime", "minute")


def lengths() -> dict[str, float]:
    durations = {}
    for name in PROMPTS:
        with wave.open(str(FILES / (name + ".wav"))) as f:
            size = f.getnframes()
            if (f.getframerate(), f.getsampwidth(), f.getnchannels()) != (16000, 2, 1):
                raise ValueError("Wrong prompt format")
            if not 1600 <= size <= 104000 or len(f.readframes(size)) != size * 2:
                raise ValueError("Truncated or oversized prompt")
            durations[name] = size / 16000
    return durations


def pack(v):
    if isinstance(v, dict):
        return b"d" + b"".join(pack(k) + pack(v[k]) for k in sorted(v)) + b"e"
    if isinstance(v, list):
        return b"l" + b"".join(pack(x) for x in v) + b"e"
    if isinstance(v, int):
        return b"i%d" % v + b"e"
    data = v.encode()
    return str(len(data)).encode() + b":" + data


def unpack(buf):
    pos = 0

    def item(depth):
        nonlocal pos
        if depth > 15:
            raise ValueError("Nested NG data")
        typ = buf[pos]
        if typ in (100, 108):
            pos += 1
            obj = {} if typ == 100 else []
            while buf[pos] != 101:
                if typ == 100:
                    key = item(depth + 1)
                    obj[key] = item(depth + 1)
                else:
                    obj.append(item(depth + 1))
            pos += 1
            return obj
        if typ == 105:
            end = buf.index(b"e", pos)
            val = int(buf[pos + 1 : end])
            pos = end + 1
            return val
        i = buf.index(b":", pos)
        size = int(buf[pos:i])
        if size < 0 or i + 1 + size > len(buf):
            raise ValueError("Bad NG length")
        pos = i + 1 + size
        return buf[i + 1 : pos].decode(errors="replace")

    result = item(0)
    if pos != len(buf) or not isinstance(result, dict):
        raise ValueError("Bad NG response")
    return result


class Relay:
    def __init__(self, port=2225):
        self.address = ("127.0.0.1", port)

    async def command(self, op, cid, tag, **kw):
        cookie = secrets.token_hex(8).encode() + b" "
        msg = pack({"command": op, "call-id": cid, "from-tag": tag, **kw})
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            s.connect(self.address)
            s.send(cookie + msg)
            data = await asyncio.wait_for(loop.sock_recv(s, 65535), 0.2)
            if not data.startswith(cookie):
                raise ValueError("NG response mismatch")
            result = unpack(data[len(cookie) :])
            if result.get("result") != "ok":
                raise RuntimeError("RTPengine rejected " + op)
            return result

    async def play(self, cid, tag, name):
        if name not in PROMPTS:
            raise ValueError("Unknown prompt")
        return await self.command("play media", cid, tag, file=str(FILES / (name + ".wav")))


class MinuteWarnings:
    """Adapter for trusted *answered* calls with a real prepaid allocation.

    There is intentionally no listener or live billing integration. A fallback
    safety timeout or unlimited call is not an airtime allowance. The caller
    alone receives the warning. The owner invokes end() on release or re-rating.
    """

    def __init__(self, relay, *, enabled=False, clock=time.monotonic):
        self.relay = relay
        self.enabled = enabled
        self.clock = clock
        self.pending = {}

    def answered(self, cid, tag, seconds, *, paid_limit=False):
        if (
            not self.enabled
            or not paid_limit
            or type(seconds) is not int
            or seconds < 60
            or not tag
            or not cid
            or cid in self.pending
        ):
            return
        due = self.clock() + seconds - 60
        self.pending[cid] = asyncio.create_task(self._warn(cid, tag, due))

    async def _warn(self, cid, tag, due):
        await asyncio.sleep(max(0, due - self.clock()))
        if (
            self.enabled
            and self.clock() - due < 1
            and self.pending.get(cid) is asyncio.current_task()
        ):
            try:
                await self.relay.play(cid, tag, "minute")
            except (OSError, TimeoutError, ValueError, RuntimeError, IndexError):
                # Never delay, terminate or retry a live conversation.
                return

    def end(self, cid):
        task = self.pending.pop(cid, None)
        if task:
            task.cancel()
