"""Open WebUI's DNS server (the resolver container, gateway/compose.yaml): passes every lookup on to
one upstream and the answer back, over UDP and TCP.

  VPN on   UPSTREAM=10.77.10.54, vpn-read, which asks the Gluetun resolver of the page-reading tool's
           tunnel (compose.vpn.yaml, vpn-net.sh)
  VPN off  UPSTREAM=127.0.0.11, Docker's own resolver, which asks the home network's

Open WebUI always points at this container (10.77.10.50), so turning the VPN on or off changes only
this container and the tools, never Open WebUI: the chat page stays up. With the VPN on there is no
fallback: while the tunnel is down, lookups get SERVFAIL rather than going to the home network's DNS.
Container names never get here: Docker answers those inside Open WebUI before asking this.
"""
import os
import socket
import socketserver
import struct

UPSTREAM = (os.environ.get("UPSTREAM", "127.0.0.11"), 53)
TIMEOUT = 5


def servfail(q):
    """The query turned into a SERVFAIL answer: same ID and question, no records."""
    if len(q) < 12:
        return None
    end = 12
    while end < len(q) and q[end]:           # the question's name: labels up to a zero byte
        end += 1 + q[end]
    end += 5                                  # the zero byte, type and class
    return q[:2] + bytes([0x80 | (q[2] & 0x79), 0x82]) + q[4:6] + b"\0" * 6 + q[12:end]


class UDP(socketserver.BaseRequestHandler):
    def handle(self):
        q, sock = self.request
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as up:
            up.settimeout(TIMEOUT)
            try:
                up.sendto(q, UPSTREAM)
                a = up.recv(65535)
            except OSError:
                a = servfail(q)
        if a:
            sock.sendto(a, self.client_address)


def recv_exact(s, n):
    b = b""
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c:
            raise ConnectionError
        b += c
    return b


class TCP(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(30)
        try:
            while True:                       # a client may send several queries on one connection
                q = recv_exact(self.request, struct.unpack("!H", recv_exact(self.request, 2))[0])
                try:
                    with socket.create_connection(UPSTREAM, TIMEOUT) as up:
                        up.sendall(struct.pack("!H", len(q)) + q)
                        a = recv_exact(up, struct.unpack("!H", recv_exact(up, 2))[0])
                except OSError:
                    a = servfail(q)
                if not a:
                    return
                self.request.sendall(struct.pack("!H", len(a)) + a)
        except (OSError, ConnectionError, struct.error):
            return


class UDPServer(socketserver.ThreadingMixIn, socketserver.UDPServer):
    daemon_threads = True


class TCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = allow_reuse_address = True


if __name__ == "__main__":
    import threading
    print(f"resolver: lookups go to {UPSTREAM[0]}", flush=True)
    threading.Thread(target=TCPServer(("0.0.0.0", 53), TCP).serve_forever, daemon=True).start()
    UDPServer(("0.0.0.0", 53), UDP).serve_forever()
