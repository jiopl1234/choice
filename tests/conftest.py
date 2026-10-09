"""All tests block external network; local services and Windows asyncio remain usable."""

import ipaddress
import socket
import urllib.request
from typing import Any
from urllib.parse import urlsplit

import httpx
import httpx2
import pytest


@pytest.fixture(autouse=True)
def forbid_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHOICE_AI_MODE", "unconfigured")
    original_lookup = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_open = urllib.request.OpenerDirector.open

    def require_loopback(host: Any) -> None:
        if isinstance(host, bytes):
            host = host.decode("ascii")
        if host == "localhost":
            return
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass
        raise AssertionError("External network is disabled in tests; use MockTransport.")

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        require_loopback(host)
        addresses = original_lookup(host, *args, **kwargs)
        for address in addresses:
            require_loopback(address[4][0])
        return addresses

    def connect(sock: socket.socket, address: Any) -> None:
        require_loopback(address[0])
        original_connect(sock, address)

    def connect_ex(sock: socket.socket, address: Any) -> int:
        require_loopback(address[0])
        return original_connect_ex(sock, address)

    def open_url(opener: Any, fullurl: Any, *args: Any, **kwargs: Any) -> Any:
        url = fullurl.get_full_url() if isinstance(fullurl, urllib.request.Request) else fullurl
        require_loopback(urlsplit(url).hostname)
        return original_open(opener, fullurl, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_url)

    # Inspect original request URLs before a localhost proxy can obscure their destination.
    for module in (httpx, httpx2):
        sync_original = module.HTTPTransport.handle_request
        async_original = module.AsyncHTTPTransport.handle_async_request

        def sync_request(transport: Any, request: Any, original: Any = sync_original) -> Any:
            require_loopback(request.url.host)
            return original(transport, request)

        async def async_request(
            transport: Any, request: Any, original: Any = async_original
        ) -> Any:
            require_loopback(request.url.host)
            return await original(transport, request)

        monkeypatch.setattr(module.HTTPTransport, "handle_request", sync_request)
        monkeypatch.setattr(module.AsyncHTTPTransport, "handle_async_request", async_request)
