"""Exercise the production address and payment restrictions without a network."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as s

service = s.Announcer(None, enabled=True, source=s.IMS_PEER, anchor=s.IMS_ANCHOR)
assert service.local == s.IMS_BIND and service.live
headers = {"content-type": ["application/sdp"]}
offer = s.session(
    s.IMS_ANCHOR, 49050, 98, "AMR-WB/16000", "sendrecv", "a=fmtp:98 octet-align=1\r\n"
)
assert s.safe_offer(headers, offer, anchor=s.IMS_ANCHOR) == offer
for bad in [
    offer.replace("49050", "48999"),
    offer.replace("49050", "50001"),
    offer.replace(s.IMS_ANCHOR, "192.0.2.1"),
    offer + "c=IN IP4 192.0.2.1\r\n",
    offer.replace("octet-align=1", "octet-align=1;mode-set=0"),
    offer.replace("RTP/AVP", "RTP/SAVP"),
]:
    assert s.safe_offer(headers, bad, anchor=s.IMS_ANCHOR) is None

sent = []
service.send = sent.append
packet = (
    f"INVITE sip:airtime-402@{s.IMS_BIND[0]}:{s.IMS_BIND[1]} SIP/2.0\r\n"
    "Via: SIP/2.0/UDP example.test;branch=z9hG4bK-test\r\n"
    "To: <sip:target@example.test>\r\nFrom: <sip:source@example.test>;tag=src\r\n"
    "Call-ID: lab\r\nCSeq: 1 INVITE\r\nContent-Length: 0\r\n\r\n"
).encode()
service.datagram_received(packet, (s.IMS_PEER[0], 9999))
service.datagram_received(packet, ("192.0.2.1", s.IMS_PEER[1]))
assert not sent
service.datagram_received(packet, s.IMS_PEER)
assert len(sent) == 1 and sent[0].startswith(b"SIP/2.0 403 ") and not service.active
