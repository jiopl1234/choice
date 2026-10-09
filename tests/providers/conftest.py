"""Provider tests may cross MockTransport, never the machine's network socket."""

import ipaddress
import socket
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def forbid_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    original_lookup = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def require_loopback(host: Any) -> None:
        # Windows asyncio creates a loopback socket pair when initializing its loop.
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass
        raise AssertionError("External network is disabled in provider tests; use MockTransport.")

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        require_loopback(host)
        return original_lookup(host, *args, **kwargs)

    def connect(sock: socket.socket, address: Any) -> None:
        require_loopback(address[0])
        original_connect(sock, address)

    def connect_ex(sock: socket.socket, address: Any) -> int:
        require_loopback(address[0])
        return original_connect_ex(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
