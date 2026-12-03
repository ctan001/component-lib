"""On-hardware test for pico_lan.py (no server needed).

Run:  mpremote connect <COMx> mount ../drivers/micropython run test_pico_lan.py
Needs: Pico LAN Module with a network cable plugged into a live switch/port.
Test names follow <function>_<situation>_<expected>.
"""
import time
import pico_lan

results = []


def check(name, condition):
    results.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name)


def test_read_version_w5500_returns_0x04():
    import machine
    chip_select = machine.Pin(pico_lan.PIN_CS, machine.Pin.OUT, value=1)
    spi = machine.SPI(0, baudrate=pico_lan.SPI_BAUDRATE_HZ, polarity=0, phase=0,
                      sck=machine.Pin(pico_lan.PIN_SCK), mosi=machine.Pin(pico_lan.PIN_MOSI),
                      miso=machine.Pin(pico_lan.PIN_MISO))
    check("read_version_w5500_returns_0x04",
          pico_lan._read_version(spi, chip_select) == pico_lan.W5500_VERSION)
    spi.deinit()


def test_wait_link_cable_plugged_returns_true(lan):
    check("wait_link_cable_plugged_returns_true", lan.wait_link(10_000))


def test_set_static_ip_valid_address_is_applied(lan):
    lan.set_static_ip("192.168.1.64")
    time.sleep_ms(500)
    check("set_static_ip_valid_address_is_applied", lan.nic.ifconfig()[0] == "192.168.1.64")


def test_service_server_absent_never_blocks_loop(lan):
    client = pico_lan.TcpClient(lan, "192.168.1.72", 5999, hello=b"x\n")  # Pi, port without listener.
    worst = 0
    last = time.ticks_ms()
    end = time.ticks_add(last, 8000)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        client.service()
        now = time.ticks_ms()
        worst = max(worst, time.ticks_diff(now, last))
        last = now
    print("worst loop gap ms:", worst)
    check("service_server_absent_never_blocks_loop", worst < 50)


test_read_version_w5500_returns_0x04()
lan = pico_lan.PicoLan()
test_set_static_ip_valid_address_is_applied(lan)  # isconnected() needs an IP first.
test_wait_link_cable_plugged_returns_true(lan)
test_service_server_absent_never_blocks_loop(lan)
print("RESULT:", "ALL PASS" if all(ok for _, ok in results) else "FAILED")
