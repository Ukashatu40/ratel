"""Synthetic SIP endpoints adapted from the Ratel trunk integration suite."""

from __future__ import annotations

import re
import socket
import uuid


class UA:
    def __init__(self, ip: str, port: int) -> None:
        self.ip, self.port = ip, port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((ip, port))
        self.sock.settimeout(3)

    def send(self, text: str, dest: tuple[str, int]) -> None:
        self.sock.sendto(text.encode(), dest)

    def recv(self, timeout: float = 3) -> dict | None:
        self.sock.settimeout(timeout)
        try:
            data, addr = self.sock.recvfrom(65535)
        except TimeoutError:
            return None
        return parse(data.decode(errors="replace"), addr)


def parse(text: str, addr: tuple[str, int]) -> dict:
    head, _, body = text.partition("\r\n\r\n")
    lines = head.split("\r\n")
    hdrs: dict[str, list[str]] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            hdrs.setdefault(k.strip().lower(), []).append(v.strip())
    return {"first": lines[0], "h": hdrs, "body": body, "addr": addr, "raw": text}


def h1(msg: dict, name: str) -> str:
    return msg["h"].get(name.lower(), [""])[0]


def reply_to(
    req: dict,
    code: int,
    reason: str,
    ua: UA,
    totag: str,
    body: str = "",
    contact: str = "",
    own_rr: bool = False,
) -> str:
    """own_rr: the UA also record-routes, as the real S-CSCF does behind the I-CSCF."""
    keep = ["via", "record-route", "from", "call-id", "cseq"]
    out = [f"SIP/2.0 {code} {reason}"]
    if own_rr:
        out.append(f"Record-Route: <sip:{ua.ip}:{ua.port};lr>")
    for k in keep:
        for v in req["h"].get(k, []):
            out.append(f"{k.title()}: {v}")
    to = h1(req, "to")
    out.append(f"To: {to}" + ("" if "tag=" in to else f";tag={totag}"))
    out.append(f"Contact: <{contact or f'sip:{ua.ip}:{ua.port}'}>")
    if body:
        out.append("Content-Type: application/sdp")
    out.append(f"Content-Length: {len(body)}")
    text = "\r\n".join(out) + "\r\n\r\n" + body
    ua.send(text, req["addr"])
    return text


def invite(
    ua: UA,
    dest: tuple[str, int],
    ruri: str,
    frm: str,
    pai: str | None,
    body: str,
    extra: str = "",
    contact: str | None = None,
) -> tuple[str, str, str]:
    cid, br, tag = (
        uuid.uuid4().hex,
        "z9hG4bK" + uuid.uuid4().hex[:12],
        uuid.uuid4().hex[:8],
    )
    lines = [
        f"INVITE {ruri} SIP/2.0",
        f"Via: SIP/2.0/UDP {ua.ip}:{ua.port};branch={br}",
        "Max-Forwards: 70",
        f"From: <{frm}>;tag={tag}",
        f"To: <{ruri}>",
        f"Call-ID: {cid}",
        "CSeq: 1 INVITE",
        f"Contact: {contact}" if contact else f"Contact: <sip:{ua.ip}:{ua.port}>",
    ]
    if pai:
        lines.append(f"P-Asserted-Identity: <{pai}>")
    lines += [x for x in extra.split("\r\n") if x]
    lines += ["Content-Type: application/sdp", f"Content-Length: {len(body)}"]
    ua.send("\r\n".join(lines) + "\r\n\r\n" + body, dest)
    return cid, br, tag


def in_dialog(
    ua: UA,
    method: str,
    cseq: int,
    final: dict,
    cid: str,
    ftag: str,
    frm: str,
    uac: bool,
) -> None:
    """ACK or BYE inside a dialog, using the Record-Route set of the final response."""
    rr = [r for v in final["h"].get("record-route", []) for r in v.split(",")]
    route = list(reversed(rr)) if uac else rr
    contact = re.search(r"<([^>]+)>", h1(final, "contact")).group(1)
    first = re.search(r"sip:([\d.]+):?(\d+)?", route[0])
    dest = (first.group(1), int(first.group(2) or 5060))
    lines = [
        f"{method} {contact} SIP/2.0",
        f"Via: SIP/2.0/UDP {ua.ip}:{ua.port};branch=z9hG4bK{uuid.uuid4().hex[:12]}",
        "Max-Forwards: 70",
        f"From: <{frm}>;tag={ftag}" if uac else f"From: {h1(final, 'to')}",
        f"To: {h1(final, 'to')}" if uac else f"To: {h1(final, 'from')}",
        f"Call-ID: {cid}",
        f"CSeq: {cseq} {method}",
        *[f"Route: {r.strip()}" for r in route],
        "Content-Length: 0",
    ]
    ua.send("\r\n".join(lines) + "\r\n\r\n", dest)
