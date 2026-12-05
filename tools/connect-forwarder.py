#!/usr/bin/env python3
"""Local TCP forwarder: 127.0.0.1:11050 -> public Zano daemon via the VM egress
proxy (HTTP CONNECT). Lets proxy-unaware tools (simplewallet) reach the
documented public daemon. Reads proxy settings from the environment only;
never logs credentials.

NOTE (fUSD Reserve Verifier): this forwarder is only needed on a machine
without direct TCP egress. On such a machine, start it first, then point
the verifier at it with --daemon-address http://127.0.0.1:11050. On a
machine with direct egress, pass the daemon address directly
(--daemon-address http://37.27.100.59:10500) and skip this script.
Copied from the spike workdir (~/workspace/zano-quest/fusd-verifier-spike/);
stdlib-only, unchanged behaviour."""
import base64
import os
import socket
import threading
import urllib.parse

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 11050
TARGET_HOST = "37.27.100.59"
TARGET_PORT = 10500


def relay(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle(client):
    try:
        proxy = urllib.parse.urlparse(os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY", ""))
        upstream = socket.create_connection((proxy.hostname, proxy.port), timeout=20)
        auth = ""
        if proxy.username:
            raw = f"{proxy.username}:{proxy.password or ''}".encode()
            auth = f"Proxy-Authorization: Basic {base64.b64encode(raw).decode()}\r\n"
        req = (
            f"CONNECT {TARGET_HOST}:{TARGET_PORT} HTTP/1.1\r\n"
            f"Host: {TARGET_HOST}:{TARGET_PORT}\r\n"
            f"{auth}\r\n"
        )
        upstream.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = upstream.recv(4096)
            if not chunk:
                raise OSError("proxy closed CONNECT")
            buf += chunk
        status = buf.split(b"\r\n", 1)[0].decode(errors="replace")
        print(f"CONNECT -> {status}", flush=True)
        if b" 200 " not in buf.split(b"\r\n", 1)[0]:
            client.close()
            upstream.close()
            return
        t1 = threading.Thread(target=relay, args=(client, upstream), daemon=True)
        t2 = threading.Thread(target=relay, args=(upstream, client), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
    except Exception as e:  # noqa: BLE001 - log and drop the connection
        print(f"forward error: {type(e).__name__}", flush=True)
    finally:
        try:
            client.close()
        except OSError:
            pass


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, LISTEN_PORT))
    srv.listen(16)
    print(f"listening {LISTEN_HOST}:{LISTEN_PORT} -> {TARGET_HOST}:{TARGET_PORT} via CONNECT", flush=True)
    while True:
        client, _ = srv.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


if __name__ == "__main__":
    main()
