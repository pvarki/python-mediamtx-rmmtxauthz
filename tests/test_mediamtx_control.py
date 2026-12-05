"""Test MediaMTX control API compatibility."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from rmmtxauthz.config import RMMTXSettings
from rmmtxauthz.mediamtx import MediaMTXControl


@pytest.mark.asyncio
@pytest.mark.parametrize("readback", ["redacted", "exact", "mismatch"])
async def test_srt_passphrase_readback(
    readback: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Accept configured or redacted values and reject a visible mismatch."""
    config = RMMTXSettings.singleton()
    expected = {
        "srtPublishPassphrase": config.srt_pub_password,
        "srtReadPassphrase": config.srt_read_password,
    }
    returned = expected.copy()
    if readback == "redacted":
        returned = dict.fromkeys(expected, "<redacted>")
    elif readback == "mismatch":
        returned["srtReadPassphrase"] = "unexpected"

    session = MagicMock()
    session.__aenter__.return_value = session
    session.patch = AsyncMock(return_value=MagicMock(status=200))
    session.get = AsyncMock(
        return_value=MagicMock(json=AsyncMock(return_value=returned))
    )
    api = MediaMTXControl()
    monkeypatch.setattr(api, "get_session", lambda: session)

    assert await api.ensure_srt_pass() is (readback != "mismatch")
    session.patch.assert_awaited_once_with(
        "/v3/config/pathdefaults/patch", json=expected, raise_for_status=False
    )
    session.get.assert_awaited_once_with("/v3/config/pathdefaults/get")
