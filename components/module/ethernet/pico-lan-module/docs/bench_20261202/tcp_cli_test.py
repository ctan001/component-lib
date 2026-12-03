# Bench test only: Pico as non-blocking TCP client to Pi server; measures loop stall during connect attempts.
import network, machine, time, socket, json, select
spi = machine.SPI(0, baudrate=10_000_000, polarity=0, phase=0, sck=machine.Pin(18), mosi=machine.Pin(19), miso=machine.Pin(16))
nic = network.WIZNET5K(spi, machine.Pin(17), machine.Pin(20))
nic.active(True)
nic.ifconfig(('192.168.1.64', '255.255.255.0', '192.168.1.1', '192.168.1.1'))
time.sleep(3)
print('link', nic.isconnected())
PI = ('192.168.1.72', 5001)
s = None; state = 'idle'; tcon = 0
t0 = time.ticks_ms(); last = t0; worst = 0; worst_at = ''
nxt = time.ticks_add(t0, 1000); seq = 0
log = []
while time.ticks_diff(time.ticks_ms(), t0) < 45000:
    now = time.ticks_ms()
    gap = time.ticks_diff(now, last); last = now
    if gap > worst: worst = gap; worst_at = state
    if state == 'idle' and time.ticks_diff(now, tcon) >= 0:
        s = socket.socket(); s.setblocking(False)
        t_a = time.ticks_ms()
        try:
            s.connect(PI)
        except OSError as e:
            pass
        log.append(('connect_call_ms', time.ticks_diff(time.ticks_ms(), t_a)))
        state = 'connecting'; tcon = time.ticks_add(now, 3000)
    elif state == 'connecting':
        p = select.poll(); p.register(s, select.POLLOUT | select.POLLERR | select.POLLHUP)
        ev = p.poll(0)
        if ev and ev[0][1] & select.POLLOUT:
            state = 'up'; log.append(('up_at_s', time.ticks_diff(now, t0) // 1000))
        elif ev or time.ticks_diff(now, tcon) >= 0:
            s.close(); s = None; state = 'idle'; tcon = time.ticks_add(now, 1000)
    elif state == 'up':
        if time.ticks_diff(now, nxt) >= 0:
            nxt = time.ticks_add(nxt, 1000); seq += 1
            try:
                s.send((json.dumps({'seq': seq}) + '\n').encode())
            except OSError as e:
                log.append(('send_err', str(e))); s.close(); s = None; state = 'idle'
print('done worst_gap_ms', worst, 'during', worst_at)
print(log)
