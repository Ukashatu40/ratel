"""No subscriber data, SIP messages, test calls or media in this check."""

import socket
import sys
from pathlib import Path

from server import BIND, IMS_BIND


def main():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.4)
        s.connect(("127.0.0.1", 2225))
        s.send(b"ready d7:command4:pinge")
        if s.recv(1024) != b"ready d6:result4:ponge":
            raise SystemExit(1)
    if sys.argv[1:] == ["--relay-only"]:
        return
    local = BIND if sys.argv[1:] == ["--isolated-trial"] else IMS_BIND
    addr = socket.inet_aton(local[0])[::-1].hex().upper() + f":{local[1]:04X}"
    if not any(
        row.split()[1] == addr for row in Path("/proc/net/udp").read_text().splitlines()[1:]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
