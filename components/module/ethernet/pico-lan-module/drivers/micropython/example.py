"""Example: bring up the Pico LAN Module and keep a TCP connection to a server.

Run:  mpremote connect <COMx> mount <this folder> run example.py
Edit MODULE_IP / SERVER_IP / SERVER_PORT first. The server must send some bytes at
least every 5 s, otherwise the client treats the connection as dead and reconnects.
"""
import time
from pico_lan import PicoLan, TcpClient, STATE_UP

MODULE_IP = "192.168.1.64"
SERVER_IP = "192.168.1.72"
SERVER_PORT = 5000

lan = PicoLan()
lan.set_static_ip(MODULE_IP)
print("link:", lan.wait_link())
client = TcpClient(lan, SERVER_IP, SERVER_PORT, hello=b'{"t":"hello"}\n')

next_send = time.ticks_ms()
sequence = 0
last_state = None
while True:
    state = client.service()
    if state != last_state:
        print("state:", state)
        last_state = state
    reply = client.receive()  # Raw chunk; a real protocol must add its own line buffer.
    if reply:
        print("rx:", reply)
    if state == STATE_UP and time.ticks_diff(time.ticks_ms(), next_send) >= 0:
        next_send = time.ticks_add(next_send, 1000)
        sequence += 1
        if not client.send(b'{"seq":%d}\n' % sequence):
            print("send failed, connection closed")
