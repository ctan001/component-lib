"""Pico LAN Module (RP2040 + W5500) MicroPython driver.

File:     pico_lan.py
Author:   Claude (for Jerry)
Created:  2026-12-02
Modified: 2026-12-02
Purpose:  Bring up the W5500 Ethernet port and provide a non-blocking TCP client
          that never stalls the caller's main loop.
Depends:  MicroPython firmware that contains network.WIZNET5K
          (official W5500_EVB_PICO build; generic RPI_PICO has no Ethernet).

How it works (verified on hardware 2026-12-02, see README):
  MicroPython drives the W5500 as a raw Ethernet MAC (MACRAW); TCP/IP runs in lwIP
  on the RP2040. W5500 hardware keep-alive and RTR/RCR therefore do NOT apply,
  so a dead peer is detected by the application-level rx timeout in TcpClient.
"""
import machine
import network
import socket
import time

# Pins of the Pico LAN Module (same as W5500-EVB-Pico). Source: ioLibrary/PICO-C wizchip_spi.h.
PIN_SCK = 18
PIN_MOSI = 19
PIN_MISO = 16
PIN_CS = 17
PIN_RST = 20
SPI_BAUDRATE_HZ = 10_000_000  # Datasheet guarantees 33.3 MHz; 10 MHz is the vendor default.

W5500_VERSION = 0x04  # VERSIONR (0x0039) always reads 0x04 (datasheet p43).
_VERSIONR_ADDR = 0x0039
_COMMON_REGISTER_BLOCK = 0  # BSB = 00000
_RESET_LOW_MS = 10  # Datasheet needs >= 0.5 ms low.
_RESET_SETTLE_MS = 100  # PLL locks within 1 ms; wait longer to be safe.

STATE_DOWN = "down"  # PHY link is down.
STATE_IDLE = "idle"  # Waiting for the next connect attempt.
STATE_CONNECTING = "connecting"
STATE_UP = "up"  # Peer has proven it is alive by sending data.


class PicoLanError(Exception):
    pass


def _read_version(spi, chip_select):
    # Variable-length frame: address high, address low, control byte (BSB, read, OM=00).
    chip_select(0)
    spi.write(bytes([_VERSIONR_ADDR >> 8, _VERSIONR_ADDR & 0xFF, _COMMON_REGISTER_BLOCK << 3]))
    version = spi.read(1)[0]
    chip_select(1)
    return version


class PicoLan:
    """Resets the chip, checks it is a W5500, then activates the interface."""

    def __init__(self):
        reset = machine.Pin(PIN_RST, machine.Pin.OUT, value=1)
        reset(0)
        time.sleep_ms(_RESET_LOW_MS)
        reset(1)
        time.sleep_ms(_RESET_SETTLE_MS)
        self._chip_select = machine.Pin(PIN_CS, machine.Pin.OUT, value=1)
        self._spi = machine.SPI(0, baudrate=SPI_BAUDRATE_HZ, polarity=0, phase=0,
                                sck=machine.Pin(PIN_SCK), mosi=machine.Pin(PIN_MOSI),
                                miso=machine.Pin(PIN_MISO))
        version = _read_version(self._spi, self._chip_select)
        if version != W5500_VERSION:
            raise PicoLanError("W5500 not found, VERSIONR=0x%02X" % version)
        self.nic = network.WIZNET5K(self._spi, self._chip_select, reset)
        self.nic.active(True)  # Constructing the object alone does not start it.

    def set_static_ip(self, ip, netmask="255.255.255.0", gateway="0.0.0.0", dns="0.0.0.0"):
        self.nic.ifconfig((ip, netmask, gateway, dns))

    def link_up(self):
        # Measured: isconnected() stays False until an IP is configured, even with the
        # cable plugged in. Call set_static_ip() before relying on this.
        return self.nic.isconnected()

    def wait_link(self, timeout_ms=10_000):
        """Blocking helper for start-up only. Link needs about 2 s to auto-negotiate."""
        start = time.ticks_ms()
        while not self.link_up():
            if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                return False
            time.sleep_ms(100)
        return True


class TcpClient:
    """Non-blocking TCP client. Call service() once per main-loop pass.

    A connection is only reported UP after the peer sends something, because
    poll(POLLOUT) reports "connected" even when the server is absent (verified).
    """

    def __init__(self, lan, host, port, hello=b"", rx_timeout_ms=5000, retry_ms=1000,
                 hello_delay_ms=300):
        self._lan = lan
        self._address = (host, port)
        self._hello = hello
        self._rx_timeout_ms = rx_timeout_ms
        self._retry_ms = retry_ms
        self._hello_delay_ms = hello_delay_ms
        self._sock = None
        self._state = STATE_DOWN
        self._connect_started = 0
        self._next_attempt = 0
        self._last_rx = 0

    @property
    def state(self):
        return self._state

    def _close(self, now):
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        self._state = STATE_IDLE
        self._next_attempt = time.ticks_add(now, self._retry_ms)

    def _begin_connect(self, now):
        self._sock = socket.socket()
        self._sock.setblocking(False)
        try:
            self._sock.connect(self._address)  # Returns at once (about 1 ms measured).
        except OSError:
            pass  # EINPROGRESS is expected for a non-blocking connect.
        self._connect_started = now
        self._state = STATE_CONNECTING

    def _send_hello(self, now):
        # The hello also proves the link: while the cable is out, send() raises EAGAIN.
        try:
            self._sock.send(self._hello)
        except OSError:
            self._close(now)
            return
        self._last_rx = now
        self._state = STATE_UP  # Provisional; rx_timeout closes it if the peer never answers.

    def send(self, data):
        """Returns False and closes the connection if the send failed."""
        if self._state != STATE_UP:
            return False
        try:
            self._sock.send(data)
        except OSError:
            self._close(time.ticks_ms())
            return False
        return True

    def receive(self):
        """Returns received bytes, or b'' when nothing arrived."""
        if self._state != STATE_UP:
            return b""
        now = time.ticks_ms()
        try:
            data = self._sock.recv(256)
        except OSError as error:
            if error.args[0] in (11, 110):  # EAGAIN / ETIMEDOUT: nothing to read yet.
                return b""
            self._close(now)
            return b""
        if data == b"":  # Peer closed the connection.
            self._close(now)
            return b""
        self._last_rx = now
        return data

    def service(self):
        """Advance the connection by at most one step. Never blocks."""
        now = time.ticks_ms()
        if not self._lan.link_up():
            if self._state != STATE_DOWN:
                self._close(now)
                self._state = STATE_DOWN
            return self._state
        if self._state == STATE_DOWN:
            self._state = STATE_IDLE
        if self._state == STATE_IDLE and time.ticks_diff(now, self._next_attempt) >= 0:
            self._begin_connect(now)
        elif (self._state == STATE_CONNECTING
              and time.ticks_diff(now, self._connect_started) >= self._hello_delay_ms):
            self._send_hello(now)
        elif self._state == STATE_UP and time.ticks_diff(now, self._last_rx) > self._rx_timeout_ms:
            self._close(now)
        return self._state
