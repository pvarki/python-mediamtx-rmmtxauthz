"""The guide link follows the configured docs address"""

import pytest

from rmmtxauthz.config import RMMTXSettings
from rmmtxauthz.web.description import guide_url


def test_guide_url_defaults_to_public_site(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing changes for a deployment that sets nothing"""
    monkeypatch.setattr(RMMTXSettings, "_singleton", RMMTXSettings())
    assert guide_url("fi") == "https://docs.opendefence.fi/fi/guides/mtx-guide"


@pytest.mark.parametrize(
    "base", ["https://docs.island.example", "https://docs.island.example/"]
)
def test_guide_url_follows_docs_base_url(
    monkeypatch: pytest.MonkeyPatch, base: str
) -> None:
    """A deployment with its own copy of the docs links to it, with or without a slash at the end"""
    monkeypatch.setattr(RMMTXSettings, "_singleton", RMMTXSettings(docs_base_url=base))
    assert guide_url("sv") == "https://docs.island.example/sv/guides/mtx-guide"
