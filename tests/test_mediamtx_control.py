"""Test MediaMTX control API compatibility."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import aiohttp
import pytest

from rmmtxauthz.config import RMMTXSettings
from rmmtxauthz.mediamtx import MediaMTXControl


@pytest.mark.asyncio
async def test_disconnect_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kick only this account on every listener, including later pages."""
    api = MediaMTXControl()
    session = MagicMock()
    session.__aenter__.return_value = session
    monkeypatch.setattr(api, "get_session", lambda: session)
    endpoints = [
        "hls/sessions",
        "webrtc/sessions",
        "rtsp/sessions",
        "rtsps/sessions",
        "rtmp/conns",
        "rtmps/conns",
        "srt/conns",
        "moq/sessions",
    ]
    reader, publisher = str(uuid4()), str(uuid4())

    def page(session_id: str, **state: str) -> MagicMock:
        response = MagicMock()
        response.__aenter__.return_value.status = 200
        response.__aenter__.return_value.json = AsyncMock(
            return_value={
                "pageCount": 2,
                "items": [
                    {"user": "viewer", "id": session_id, **state},
                    {"user": "viewer2", "id": str(uuid4()), **state},
                ],
            }
        )
        return response

    pages = [page(reader, state="read"), page(publisher, state="publish")]
    session.get.side_effect = pages * len(endpoints)
    session.post.return_value.__aenter__.return_value.status = 404
    await api.disconnect_user("viewer")
    assert {call.args[0] for call in session.post.call_args_list} == {
        f"/v3/{endpoint}/kick/{sid}"
        for endpoint in endpoints
        for sid in (reader, publisher)
    }
    assert [call.kwargs["params"]["page"] for call in session.get.call_args_list] == [
        0,
        1,
    ] * len(endpoints)

    disabled = MagicMock()
    disabled.__aenter__.return_value.status = 404
    session.post.reset_mock()
    session.get.side_effect = [page(reader), page(publisher)] + [disabled] * (
        len(endpoints) - 1
    )
    await api.disconnect_user("viewer")
    assert session.post.call_count == 2
    session.get.side_effect = [disabled] * len(endpoints)
    with pytest.raises(aiohttp.ClientError, match="No MediaMTX"):
        await api.disconnect_user("viewer")

    session.get.side_effect = [*pages, TimeoutError(), *pages] + [disabled] * (
        len(endpoints) - 3
    )
    session.post.reset_mock()
    session.post.return_value.__aenter__.return_value.status = 503
    with pytest.raises(aiohttp.ClientError):
        await api.disconnect_user("viewer")
    assert session.post.call_count == 4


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


@pytest.mark.asyncio
async def test_list_paths_paginates_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Collect every control page without generating direct playback URLs."""
    session = MagicMock()
    session.__aenter__.return_value = session
    pages = []
    for name in ("cam1", "cam2"):
        page = MagicMock()
        page.__aenter__.return_value.json = AsyncMock(
            return_value={"pageCount": 2, "items": [{"name": name}]}
        )
        pages.append(page)
    session.get.side_effect = pages
    api = MediaMTXControl()
    monkeypatch.setattr(api, "get_session", lambda: session)

    assert await api.list_paths() == [{"name": "cam1"}, {"name": "cam2"}]
    assert [call.kwargs["params"]["page"] for call in session.get.call_args_list] == [
        0,
        1,
    ]
