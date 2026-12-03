# Bench test only: cable-pull behaviour. Pico = non-blocking client, 1 Hz send, Pi acks each line.
# Detects loss by (a) PHY link, (b) send error, (c) no rx for RX_TIMEOUT s. Logs every event with seconds since start.
import network, machine, time, socket, json, select
spi = machine.SPI(0, baudrate=10_000_000, polarity=0, phase=0, sck=machine.Pin(18), mosi=machine.Pin(19), miso=machine.Pin(16))
nic = network.WIZNET5K(spi, machine.Pin(17), machine.Pin(20))
nic.active(True)
nic.ifconfig(('192.168.1.64', '255.255.255.0', '192.168.1.1', '192.168.1.1'))
time.sleep(3)
PI = ('192.168.1.72', 5002)
RX_TIMEOUT = 5000
T0 = time.ticks_ms()
def ev(*a): print('%7.2f' % (time.ticks_diff(time.ticks_ms(), T0) / 1000), *a)
ev('start link', nic.isconnected())
s = None; state = 'idle'; tnext = 0; last_rx = 0; nxt = 0; seq = 0; link = nic.isconnected(); worst = 0; last = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), T0) < 300000:
    now = time.ticks_ms()
    worst = max(worst, time.ticks_diff(now, last)); last = now
    l = nic.isconnected()
    if l != link:
        link = l; ev('PHY link ->', l)
    if state == 'idle' and time.ticks_diff(now, tnext) >= 0:
        s = socket.socket(); s.setblocking(False)
        try: s.connect(PI)
        except OSError: pass
        state = 'connecting'; tc = now; ev('connect started')
    elif state == 'connecting':
        if time.ticks_diff(now, tc) > 300:
            try:
                s.send(b'{"hello":1}\n'); state = 'up'; last_rx = now; nxt = now; ev('hello sent -> up')
            except OSError as e:
                ev('hello err', e); s.close(); s = None; state = 'idle'; tnext = time.ticks_add(now, 1000)
    elif state == 'up':
        try:
            d = s.recv(64)
            if d: last_rx = now
            elif d == b'': ev('peer closed'); s.close(); s = None; state = 'idle'; tnext = time.ticks_add(now, 1000); continue
        except OSError as e:
            if e.args[0] not in (11, 110): ev('recv err', e); s.close(); s = None; state = 'idle'; tnext = time.ticks_add(now, 1000); continue
        if time.ticks_diff(now, nxt) >= 0:
            nxt = time.ticks_add(nxt, 1000); seq += 1
            try: s.send((json.dumps({'seq': seq}) + '\n').encode())
            except OSError as e:
                ev('send err', e, 'seq', seq); s.close(); s = None; state = 'idle'; tnext = time.ticks_add(now, 1000); continue
        if time.ticks_diff(now, last_rx) > RX_TIMEOUT:
            ev('RX TIMEOUT (no ack for 5 s) -> close'); s.close(); s = None; state = 'idle'; tnext = time.ticks_add(now, 1000)
ev('done worst_loop_gap_ms', worst)
