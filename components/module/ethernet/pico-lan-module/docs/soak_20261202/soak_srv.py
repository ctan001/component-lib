"""Pi-side server for the overnight soak test of pico_lan.TcpClient.

File:    soak_srv.py   (runs on the Raspberry Pi, python3, stdlib only)
Purpose: Accept the Pico, answer every line with "ack", send "ping" once per second so the
         Pico's 5 s rx watchdog stays satisfied, and log connection events plus one
         counter line per minute. Runs until killed. Log: stdout (redirect to a file).
"""
import select
import socket
import time

PORT = 5000
PING_PERIOD_S = 1.0
REPORT_PERIOD_S = 60.0

start = time.time()


def log(*parts):
    print("%9.1f" % (time.time() - start), *parts, flush=True)


listener = socket.socket()
listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
listener.bind(("0.0.0.0", PORT))
listener.listen(2)
log("listening", PORT)

clients = {}  # socket -> peer address
counts = {"accepted": 0, "closed": 0, "rx_bytes": 0, "rx_reads": 0, "pings": 0}
next_ping = time.time() + PING_PERIOD_S
next_report = time.time() + REPORT_PERIOD_S


def drop(sock, why):
    log("closing", clients.get(sock), why)
    counts["closed"] += 1
    clients.pop(sock, None)
    sock.close()


while True:
    readable, _, _ = select.select([listener] + list(clients), [], [], 0.2)
    for sock in readable:
        if sock is listener:
            conn, addr = listener.accept()
            for old, old_addr in list(clients.items()):
                if old_addr[0] == addr[0]:  # Same board reconnected: replace the stale one.
                    drop(old, "replaced by new connection")
            clients[conn] = addr
            counts["accepted"] += 1
            log("accepted", addr)
            continue
        try:
            data = sock.recv(1024)
        except OSError as error:
            drop(sock, "recv error %r" % error)
            continue
        if not data:
            drop(sock, "peer closed")
            continue
        counts["rx_bytes"] += len(data)
        counts["rx_reads"] += 1
        try:
            sock.sendall(b"ack\n")
        except OSError as error:
            drop(sock, "send error %r" % error)
    now = time.time()
    if now >= next_ping:
        next_ping = now + PING_PERIOD_S
        for sock in list(clients):
            try:
                sock.sendall(b"ping\n")
                counts["pings"] += 1
            except OSError as error:
                drop(sock, "ping error %r" % error)
    if now >= next_report:
        next_report = now + REPORT_PERIOD_S
        log("STAT", counts, "clients", len(clients))
