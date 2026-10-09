"""The shared test fixture rejects external targets before proxies can hide them."""

import os
import urllib.request
from types import ModuleType

import httpx
import httpx2
import pytest


def test_default_process_mode_is_unconfigured() -> None:
    assert os.environ["CHOICE_AI_MODE"] == "unconfigured"


@pytest.mark.parametrize("module", [httpx, httpx2], ids=["llm_httpx", "jev_httpx2"])
def test_real_transport_rejects_external_url_even_with_a_local_proxy(module: ModuleType) -> None:
    with module.Client(proxy="http://127.0.0.1:9") as client:
        with pytest.raises(AssertionError, match="External network is disabled"):
            client.get("https://provider.invalid/v1")


def test_url_open_rejects_external_schema_before_proxy_or_dns() -> None:
    with pytest.raises(AssertionError, match="External network is disabled"):
        urllib.request.urlopen("https://remote.invalid/schema")
