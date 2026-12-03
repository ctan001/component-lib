# Bench test only (not product firmware): W5500 TCP server, non-blocking, 1 Hz JSON line.
import network, machine, time, socket, json
spi = machine.SPI(0, baudrate=10_000_000, polarity=0, phase=0, sck=machine.Pin(18), mosi=machine.Pin(19), miso=machine.Pin(16))
nic = network.WIZNET5K(spi, machine.Pin(17), machine.Pin(20))
nic.active(True)
nic.ifconfig(('192.168.1.64', '255.255.255.0', '192.168.1.1', '192.168.1.1'))
time.sleep(3)
print('link', nic.isconnected(), nic.ifconfig())
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(('0.0.0.0', 5000))
srv.listen(1)
srv.setblocking(False)
cli = None
seq = 0
t0 = time.ticks_ms()
nxt = time.ticks_add(t0, 1000)
worst = 0
last = t0
END = 40_000
while time.ticks_diff(time.ticks_ms(), t0) < END:
    now = time.ticks_ms()
    worst = max(worst, time.ticks_diff(now, last)); last = now
    if cli is None:
        try:
            cli, addr = srv.accept(); cli.setblocking(False); print('accept', addr)
        except OSError:
            pass
    else:
        try:
            d = cli.recv(64)
            if d:
                print('rx', d)
            elif d == b'':
                print('peer closed'); cli.close(); cli = None
        except OSError:
            pass
    if time.ticks_diff(now, nxt) >= 0:
        nxt = time.ticks_add(nxt, 1000)
        seq += 1
        if cli:
            try:
                cli.send((json.dumps({'seq': seq, 'ms': now}) + '\n').encode())
            except OSError as e:
                print('send err', e); cli.close(); cli = None
print('done worst_loop_gap_ms', worst)
