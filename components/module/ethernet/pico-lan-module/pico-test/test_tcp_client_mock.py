"""PC-side test of the TcpClient state machine with a fake socket and fake clock.

File:    test_tcp_client_mock.py
Run:     py -3 pico-test/test_tcp_client_mock.py      (CPython, no hardware)
Purpose: Covers the failure paths the hardware test cannot reach (partial send, refused,
         peer close, close() raising, tick wrap-around). Names: <function>_<situation>_<expected>.
"""
import errno
import os
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "drivers", "micropython"))

TICK_PERIOD = 2 ** 30  # MicroPython ticks_ms wraps here.
clock = {"ms": 0}


def _ticks_ms():
    return clock["ms"] % TICK_PERIOD


def _ticks_add(ticks, delta):
    return (ticks + delta) % TICK_PERIOD


def _ticks_diff(a, b):
    diff = (a - b) % TICK_PERIOD
    return diff - TICK_PERIOD if diff >= TICK_PERIOD // 2 else diff


time.ticks_ms, time.ticks_add, time.ticks_diff = _ticks_ms, _ticks_add, _ticks_diff
sys.modules["machine"] = types.ModuleType("machine")
sys.modules["network"] = types.ModuleType("network")


class FakeSocket:
    """Scriptable socket: class attributes set the behaviour of the next instance."""
    connect_error = OSError(errno.EINPROGRESS)
    create_error = None
    send_result = None  # None means "all bytes written".
    send_error = None
    recv_script = []  # Items: bytes, or an OSError to raise.
    close_error = None
    last = None

    def __init__(self):
        if FakeSocket.create_error:
            raise FakeSocket.create_error
        self.closed = False
        FakeSocket.last = self

    def setblocking(self, flag):
        pass

    def connect(self, address):
        if FakeSocket.connect_error:
            raise FakeSocket.connect_error

    def send(self, data):
        if FakeSocket.send_error:
            raise FakeSocket.send_error
        return len(data) if FakeSocket.send_result is None else FakeSocket.send_result

    def recv(self, size):
        item = FakeSocket.recv_script.pop(0) if FakeSocket.recv_script else OSError(errno.EAGAIN)
        if isinstance(item, OSError):
            raise item
        return item

    def close(self):
        self.closed = True
        if FakeSocket.close_error:
            raise FakeSocket.close_error


def _reset_fake():
    FakeSocket.connect_error = OSError(errno.EINPROGRESS)
    FakeSocket.create_error = None
    FakeSocket.send_result = None
    FakeSocket.send_error = None
    FakeSocket.recv_script = []
    FakeSocket.close_error = None
    FakeSocket.last = None


sys.modules["socket"] = types.ModuleType("socket")
sys.modules["socket"].socket = FakeSocket
import pico_lan  # noqa: E402


class FakeLan:
    link = True

    def link_up(self):
        return FakeLan.link


def make_client(start_ms=0, **kwargs):
    _reset_fake()
    FakeLan.link = True
    clock["ms"] = start_ms
    return pico_lan.TcpClient(FakeLan(), "h", 1, b"hi\n", **kwargs)


def advance(client, ms, step=50):
    for _ in range(ms // step):
        clock["ms"] += step
        client.service()


def reach_awaiting_hello(client):
    advance(client, 400)  # idle -> connecting -> hello sent (300 ms delay)
    assert client.state == pico_lan.STATE_AWAITING_HELLO, client.state


def reach_up(client):
    reach_awaiting_hello(client)
    FakeSocket.recv_script = [b"x"]
    assert client.receive() == b"x"
    assert client.state == pico_lan.STATE_UP


def test_init_empty_hello_raises_value_error():
    try:
        pico_lan.TcpClient(FakeLan(), "h", 1, b"")
    except ValueError:
        return
    raise AssertionError("no ValueError")


def test_init_zero_timeout_raises_value_error():
    try:
        pico_lan.TcpClient(FakeLan(), "h", 1, b"x", rx_timeout_ms=0)
    except ValueError:
        return
    raise AssertionError("no ValueError")


def test_service_socket_creation_fails_does_not_raise_and_retries():
    client = make_client()
    FakeSocket.create_error = OSError(errno.ENOMEM)
    advance(client, 100)
    assert client.state == pico_lan.STATE_IDLE


def test_service_connect_refused_closes_and_waits_retry():
    client = make_client(retry_ms=1000)
    FakeSocket.connect_error = OSError(errno.ECONNREFUSED)
    advance(client, 100)
    assert client.state == pico_lan.STATE_IDLE and FakeSocket.last.closed
    FakeSocket.connect_error = OSError(errno.EINPROGRESS)
    advance(client, 1100)
    assert client.state in (pico_lan.STATE_CONNECTING, pico_lan.STATE_AWAITING_HELLO)


def test_service_hello_partial_write_closes():
    client = make_client()
    FakeSocket.send_result = 1
    advance(client, 400)
    assert client.state == pico_lan.STATE_IDLE


def test_service_hello_send_error_closes():
    client = make_client()
    FakeSocket.send_error = OSError(errno.EAGAIN)
    advance(client, 400)
    assert client.state == pico_lan.STATE_IDLE


def test_send_awaiting_hello_is_rejected():
    client = make_client()
    reach_awaiting_hello(client)
    assert client.send(b"cmd") is False
    assert client.state == pico_lan.STATE_AWAITING_HELLO


def test_receive_first_data_moves_to_up():
    client = make_client()
    reach_up(client)


def test_send_up_partial_write_returns_false_and_closes():
    client = make_client()
    reach_up(client)
    FakeSocket.send_result = 1
    assert client.send(b"abc") is False
    assert client.state == pico_lan.STATE_IDLE


def test_send_up_full_write_returns_true():
    client = make_client()
    reach_up(client)
    assert client.send(b"abc") is True and client.state == pico_lan.STATE_UP


def test_receive_eagain_keeps_connection():
    client = make_client()
    reach_up(client)
    assert client.receive() == b"" and client.state == pico_lan.STATE_UP


def test_receive_peer_closed_goes_idle():
    client = make_client()
    reach_up(client)
    FakeSocket.recv_script = [b""]
    assert client.receive() == b"" and client.state == pico_lan.STATE_IDLE


def test_receive_connection_reset_goes_idle():
    client = make_client()
    reach_up(client)
    FakeSocket.recv_script = [OSError(errno.ECONNRESET)]
    client.receive()
    assert client.state == pico_lan.STATE_IDLE


def test_service_rx_timeout_closes_connection():
    client = make_client(rx_timeout_ms=5000)
    reach_up(client)
    advance(client, 5100)
    assert client.state == pico_lan.STATE_IDLE


def test_service_server_silent_after_hello_times_out():
    client = make_client(rx_timeout_ms=5000)
    reach_awaiting_hello(client)
    advance(client, 5100)
    assert client.state in (pico_lan.STATE_IDLE, pico_lan.STATE_CONNECTING)


def test_close_raises_oserror_state_still_reset():
    client = make_client()
    reach_up(client)
    FakeSocket.close_error = OSError(errno.EBADF)
    FakeSocket.recv_script = [b""]
    client.receive()
    assert client.state == pico_lan.STATE_IDLE and client._sock is None


def test_service_link_lost_goes_down_then_recovers():
    client = make_client()
    reach_up(client)
    FakeLan.link = False
    advance(client, 100)
    assert client.state == pico_lan.STATE_DOWN
    FakeLan.link = True
    advance(client, 2000)
    assert client.state != pico_lan.STATE_DOWN


def test_init_timeout_above_half_tick_period_raises_value_error():
    try:
        pico_lan.TcpClient(FakeLan(), "h", 1, b"x", rx_timeout_ms=TICK_PERIOD // 2)
    except ValueError:
        return
    raise AssertionError("no ValueError")


def test_service_link_up_raises_oserror_treated_as_link_down():
    client = make_client()
    reach_up(client)
    FakeLan.link = OSError(errno.EIO)

    class Raising(FakeLan):
        def link_up(self):
            raise OSError(errno.EIO)

    client._lan = Raising()
    advance(client, 100)
    assert client.state == pico_lan.STATE_DOWN


def test_service_link_restored_reconnects_without_retry_wait():
    client = make_client(retry_ms=5000)
    reach_up(client)
    FakeLan.link = False
    advance(client, 100)
    FakeLan.link = True
    advance(client, 100)  # Far less than retry_ms.
    assert client.state == pico_lan.STATE_CONNECTING


def test_service_tick_wraparound_still_connects_and_times_out():
    client = make_client(start_ms=TICK_PERIOD - 1000, rx_timeout_ms=5000)
    reach_up(client)  # clock crosses the wrap point during this
    advance(client, 5100)
    assert client.state == pico_lan.STATE_IDLE


def test_service_after_long_uptime_first_connect_is_immediate():
    client = make_client(start_ms=TICK_PERIOD // 2 + 5)
    advance(client, 100)
    assert client.state == pico_lan.STATE_CONNECTING


failed = 0
for name, function in sorted(globals().items()):
    if name.startswith("test_"):
        try:
            function()
            print("PASS", name)
        except Exception as error:  # noqa: BLE001  (report any failure, keep going)
            failed += 1
            print("FAIL", name, repr(error))
print("RESULT:", "ALL PASS" if not failed else "%d FAILED" % failed)
sys.exit(1 if failed else 0)
