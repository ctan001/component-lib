"""Overnight soak test client for pico_lan.TcpClient (runs on the Pico).

File:    soak_client.py
Run:     mpremote connect COM11 cp ../../drivers/micropython/pico_lan.py :   (once)
         mpremote connect COM11 run soak_client.py > log.txt
Purpose: Keep the TCP link to the Pi for hours; every 60 s print one STAT line with
         uptime, state changes, reconnects, worst loop gap, bytes, free heap.
         Any unexpected exception is printed and counted, and the loop continues
         (test harness only; the driver itself is supposed to never raise OSError).
"""
import gc
import sys
import time
from pico_lan import PicoLan, TcpClient, STATE_UP

MODULE_IP = "192.168.1.64"
SERVER_IP = "192.168.1.72"
SERVER_PORT = 5000
SEND_PERIOD_MS = 1000
REPORT_PERIOD_MS = 60_000

lan = PicoLan()
lan.set_static_ip(MODULE_IP)
print("link:", lan.wait_link())
client = TcpClient(lan, SERVER_IP, SERVER_PORT, hello=b'{"t":"hello"}\n')

t0 = time.ticks_ms()
stats = {"changes": 0, "ups": 0, "sent": 0, "send_fail": 0, "rx_bytes": 0, "exceptions": 0}
worst_gap = 0
window_worst_gap = 0
last_state = None
last_loop = t0
next_send = t0
next_report = time.ticks_add(t0, REPORT_PERIOD_MS)


def elapsed_s():
    return time.ticks_diff(time.ticks_ms(), t0) // 1000


while True:
    try:
        state = client.service()
        if state != last_state:
            stats["changes"] += 1
            if state == STATE_UP:
                stats["ups"] += 1
            print("%7d s  state %s -> %s" % (elapsed_s(), last_state, state))
            last_state = state
        data = client.receive()
        stats["rx_bytes"] += len(data)
        now = time.ticks_ms()
        if state == STATE_UP and time.ticks_diff(now, next_send) >= 0:
            next_send = time.ticks_add(now, SEND_PERIOD_MS)
            if client.send(b'{"t":"s","n":%d}\n' % stats["sent"]):
                stats["sent"] += 1
            else:
                stats["send_fail"] += 1
        gap = time.ticks_diff(now, last_loop)
        last_loop = now
        window_worst_gap = max(window_worst_gap, gap)
        worst_gap = max(worst_gap, gap)
        if time.ticks_diff(now, next_report) >= 0:
            next_report = time.ticks_add(next_report, REPORT_PERIOD_MS)
            gc.collect()
            print("%7d s  STAT state=%s worst_gap_ms(win/all)=%d/%d free=%d %s"
                  % (elapsed_s(), state, window_worst_gap, worst_gap, gc.mem_free(), stats))
            window_worst_gap = 0
    except Exception as error:  # Harness only: record and keep soaking.
        stats["exceptions"] += 1
        print("%7d s  EXCEPTION" % elapsed_s())
        sys.print_exception(error)
        time.sleep_ms(100)
