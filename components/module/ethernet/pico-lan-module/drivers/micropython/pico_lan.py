"""Pico LAN Module (RP2040 + W5500) MicroPython driver.

File:     pico_lan.py
Author:   Claude (for Jerry)
Created:  2026-12-02
Modified: 2026-12-02 (Rev0.02, after Codex review, see msa312 review/codex_pico_lan_driver_20261202.md)
Purpose:  Bring up the W5500 Ethernet port and provide a non-blocking TCP client
          that never stalls or raises into the caller's main loop.
Depends:  MicroPython firmware that contains network.WIZNET5K
          (official W5500_EVB_PICO build; generic RPI_PICO has no Ethernet).

How it works (verified on hardware 2026-12-02 with firmware v1.29.0 only):
  MicroPython drives the W5500 as a raw Ethernet MAC (MACRAW); TCP/IP runs in lwIP
  on the RP2040. W5500 hardware keep-alive and RTR/RCR therefore do NOT apply,
  so a dead peer is detected by the application-level rx timeout in TcpClient.

Contract of TcpClient: it moves raw bytes only (no framing). Call service() once per
main-loop pass. service()/send()/receive() never raise OSError (socket and link errors
become state changes); other exception types are not caught.
send() is all-or-fail: a partial write closes the connection and the caller must resend
the whole application message after reconnect.
rx_timeout_ms is only a byte-arrival watchdog: any bytes from the peer keep the link UP,
so the protocol layer must validate framing, heartbeat and command freshness itself.
Known limit: after connect() we wait hello_delay_ms (observed enough on v1.29.0) instead of
checking connect completion; if the connect had failed, recovery takes up to rx_timeout_ms.
"""
import errno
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
SPI_BAUDRATE_HZ = 10_000_000  # Our choice, tested OK. Datasheet guarantees 33.3 MHz (p61).

W5500_VERSION = 0x04  # VERSIONR (0x0039) reads 0x04 (datasheet p43).
_VERSIONR_ADDR = 0x0039
_COMMON_REGISTER_BLOCK = 0  # BSB = 00000
_RESET_LOW_MS = 10  # Datasheet needs >= 0.5 ms low (p60).
_RESET_SETTLE_MS = 100  # PLL locks within 1 ms (p60); wait longer to be safe.
_LINK_POLL_MS = 100  # wait_link() polling period.
_RECV_BYTES = 256  # Largest chunk returned by one receive().
_MAX_TIMEOUT_MS = 2 ** 29 - 1  # ticks_diff() is only valid below half the 2**30 tick period.

STATE_DOWN = "down"  # PHY link is down.
STATE_IDLE = "idle"  # Waiting for the next connect attempt.
STATE_CONNECTING = "connecting"
STATE_AWAITING_HELLO = "awaiting_hello"  # Hello sent; peer has not sent anything yet.
STATE_UP = "up"  # Peer has proven it is alive by sending data.

_RETRYABLE_ERRNO = (errno.EAGAIN, errno.ETIMEDOUT)  # "Nothing to read yet" on this port.


class PicoLanError(Exception):
    pass


def _read_version(spi, chip_select):
    # Variable-length frame: address high, address low, control byte (BSB, read, OM=00).
    chip_select(0)
    try:
        spi.write(bytes([_VERSIONR_ADDR >> 8, _VERSIONR_ADDR & 0xFF, _COMMON_REGISTER_BLOCK << 3]))
        return spi.read(1)[0]
    finally:
        chip_select(1)


def _error_code(error):
    return error.args[0] if error.args else None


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
        # Measured on v1.29.0 only: isconnected() stays False until an IP is configured,
        # even with the cable plugged in. Call set_static_ip() before relying on this.
        return self.nic.isconnected()

    def wait_link(self, timeout_ms=10_000):
        """Blocking helper for start-up only. Link needs about 2 s to auto-negotiate."""
        start = time.ticks_ms()
        while not self.link_up():
            if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                return False
            time.sleep_ms(_LINK_POLL_MS)
        return True


class TcpClient:
    """Non-blocking TCP client. Call service() once per main-loop pass.

    A connection is only reported UP after the peer sends something, because
    poll(POLLOUT) reports "connected" even when the server is absent (verified).
    The peer must therefore send data at least every rx_timeout_ms, or the client
    treats the connection as dead and reconnects.
    """

    def __init__(self, lan, host, port, hello, rx_timeout_ms=5000, retry_ms=1000,
                 hello_delay_ms=300):
        if not hello:
            raise ValueError("hello must be non-empty")
        if not all(0 < t <= _MAX_TIMEOUT_MS for t in (rx_timeout_ms, retry_ms, hello_delay_ms)):
            raise ValueError("timeouts must be in 1..%d ms" % _MAX_TIMEOUT_MS)
        self._lan = lan
        self._address = (host, port)
        self._hello = hello
        self._rx_timeout_ms = rx_timeout_ms
        self._retry_ms = retry_ms
        self._hello_delay_ms = hello_delay_ms  # Observed wait for connect() to finish (v1.29.0).
        self._sock = None
        self._state = STATE_DOWN
        self._connect_started = 0
        self._next_attempt = time.ticks_ms()
        self._last_rx = 0

    @property
    def state(self):
        return self._state

    def _link_ok(self):
        try:
            return self._lan.link_up()
        except OSError:
            return False  # A chip/driver error is treated as link down.

    def _close(self, now):
        try:
            if self._sock is not None:
                self._sock.close()
        except OSError:
            pass  # Nothing more can be done; the socket is dropped either way.
        finally:
            self._sock = None
            self._state = STATE_IDLE
            self._next_attempt = time.ticks_add(now, self._retry_ms)

    def _begin_connect(self, now):
        try:
            self._sock = socket.socket()
            self._sock.setblocking(False)
            self._sock.connect(self._address)  # Returned within about 1 ms on v1.29.0.
        except OSError as error:
            if _error_code(error) != errno.EINPROGRESS:  # EINPROGRESS is the normal case.
                self._close(now)
                return
        self._connect_started = now
        self._state = STATE_CONNECTING

    def _send_hello(self, now):
        # Observed on v1.29.0: while the cable is out, send() raises EAGAIN, so a failed hello
        # write also catches a dead link.
        if self._write(self._hello):
            self._last_rx = now  # The rx timeout runs from here.
            self._state = STATE_AWAITING_HELLO
        else:
            self._close(now)

    def _write(self, data):
        """True only if the whole buffer was written; partial writes count as failure."""
        try:
            return self._sock.send(data) == len(data)
        except OSError:
            return False

    def send(self, data):
        """Returns False and closes the connection if not UP or the write failed."""
        if self._state != STATE_UP:
            return False
        if self._write(data):
            return True
        self._close(time.ticks_ms())
        return False

    def receive(self):
        """Returns received bytes (raw chunk, may hold part of a line), or b'' if none."""
        if self._state not in (STATE_AWAITING_HELLO, STATE_UP):
            return b""
        now = time.ticks_ms()
        try:
            data = self._sock.recv(_RECV_BYTES)
        except OSError as error:
            if _error_code(error) not in _RETRYABLE_ERRNO:
                self._close(now)
            return b""
        if data == b"":  # Peer closed the connection.
            self._close(now)
            return b""
        self._last_rx = now
        self._state = STATE_UP
        return data

    def service(self):
        """Advance the connection by at most one step. Never blocks. Must run every pass."""
        now = time.ticks_ms()
        if not self._link_ok():
            if self._state != STATE_DOWN:
                self._close(now)
                self._state = STATE_DOWN
            return self._state
        if self._state == STATE_DOWN:
            self._state = STATE_IDLE
            self._next_attempt = now  # Cable is back: reconnect at once, no retry wait.
        if self._state == STATE_IDLE and time.ticks_diff(now, self._next_attempt) >= 0:
            self._begin_connect(now)
        elif (self._state == STATE_CONNECTING
              and time.ticks_diff(now, self._connect_started) >= self._hello_delay_ms):
            self._send_hello(now)
        elif (self._state in (STATE_AWAITING_HELLO, STATE_UP)
              and time.ticks_diff(now, self._last_rx) >= self._rx_timeout_ms):
            self._close(now)
        return self._state
