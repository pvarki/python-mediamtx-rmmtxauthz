"""Playback is scoped to the current user, path and protocol."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import aiohttp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rmmtxauthz.db.errors import Deleted
from rmmtxauthz.db.user import User
from rmmtxauthz.mediamtx import MediaMTXControl
from rmmtxauthz.web.playback import playlist, session_key, valid_path

PREFIX = "/api/v1/playback"
CAMERA = "live/icu/CAM1/phone"
LONG_CAMERA = CAMERA.ljust(512, "a")
INGRESS = "traefik.traefik-system.serviceaccount.identity.linkerd.cluster.local"
HLS = f"{PREFIX}/hls/{CAMERA}/"
WHEP = f"{PREFIX}/whep/{CAMERA}/whep"


@pytest.fixture
def account(monkeypatch: pytest.MonkeyPatch) -> User:
    """An ordinary viewer watching a different user's camera."""
    user = User(rmuuid=uuid4(), username="viewer")
    monkeypatch.setattr(User, "by_username", AsyncMock(return_value=user))
    return user


@pytest.fixture
def client(
    app_instance: FastAPI, account: User, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    """Inject a fake upstream, retaining the actual mTLS dependency."""
    monkeypatch.setattr(app_instance.state, "playback", AsyncMock(), raising=False)
    monkeypatch.setenv("MTLS_TRUST_L5D", "true")
    monkeypatch.setenv("MTLS_TRUSTED_INGRESS_IDENTITIES", f"other, {INGRESS}")
    return TestClient(
        app_instance,
        headers={
            "X-ClientCert-DN": f"CN={account.username},O=test",
            "l5d-client-id": INGRESS,
            "Callsign": account.username,
            "Callsign-Valid": "true",
        },
    )


def test_discovery(
    client: TestClient, account: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never include inactive paths, metadata or credentials in the dashboard API."""
    paths = AsyncMock(
        return_value=[
            {"name": CAMERA, "online": True, "secret": account.mtxpassword},
            {"name": LONG_CAMERA, "online": True},
            {"name": LONG_CAMERA + "a", "online": True},
            {"name": "offline", "online": False},
            {"name": "https://example.org", "online": True},
        ]
    )
    monkeypatch.setattr(MediaMTXControl, "list_paths", paths)
    response = client.get(f"{PREFIX}/streams")
    assert response.json() == [CAMERA, LONG_CAMERA]
    assert "no-store" in response.headers["cache-control"]
    monkeypatch.setattr(User, "by_username", AsyncMock(side_effect=Deleted()))
    assert client.get(f"{PREFIX}/streams").status_code == 403
    assert client.get(HLS + "index.m3u8").status_code == 403
    paths.assert_awaited_once()


def test_auth(unauth_testclient: TestClient) -> None:
    """The playback routes cannot be used without the certificate identity."""
    assert unauth_testclient.get(f"{PREFIX}/streams").status_code in (401, 403)
    assert unauth_testclient.get(HLS + "index.m3u8").status_code in (401, 403)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("l5d-client-id", None),
        ("l5d-client-id", "untrusted"),
        ("Callsign-Valid", None),
        ("Callsign-Valid", "false"),
        ("Callsign", None),
        ("Callsign", "another"),
        ("Callsign", "viewer,another"),
        ("X-ClientCert-DN", None),
    ],
)
def test_unverified_viewer(
    client: TestClient, name: str, value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every playback endpoint rejects incomplete or conflicting identity before lookup."""
    lookup = AsyncMock()
    monkeypatch.setattr(User, "by_username", lookup)
    if value is None:
        del client.headers[name]
    else:
        client.headers[name] = value
    assert client.get(f"{PREFIX}/streams").status_code == 403
    assert client.get(HLS + "index.m3u8").status_code == 403
    assert client.post(WHEP).status_code == 403
    assert client.delete(WHEP + "/token").status_code == 403
    lookup.assert_not_awaited()


def test_ingress_required(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A certificate alone or a lateral service identity cannot grant playback."""
    monkeypatch.setenv("MTLS_TRUST_L5D", "false")
    assert client.get(f"{PREFIX}/streams").status_code == 403
    monkeypatch.setenv("MTLS_TRUST_L5D", "true")
    monkeypatch.delenv("MTLS_TRUSTED_INGRESS_IDENTITIES")
    client.headers["Callsign"] = INGRESS
    assert client.get(f"{PREFIX}/streams").status_code == 403


@pytest.mark.parametrize("camera", [CAMERA, LONG_CAMERA])
def test_hls(
    client: TestClient, app_instance: FastAPI, account: User, camera: str
) -> None:
    """Session IDs stay on the server and low-latency updates preserve the binding."""
    hls = f"{PREFIX}/hls/{camera}/"
    session_id = str(uuid4())
    call = app_instance.state.playback.request
    result = call.return_value = MagicMock(status=200)
    result.text = AsyncMock(
        return_value=f"#EXTM3U\nvideo1_stream.m3u8?session={session_id}\n"
    )
    master = client.get(
        hls + "index.m3u8?pass=ignored", headers={"Authorization": "ignored"}
    )
    assert master.status_code == 200 and session_id not in master.text
    variant = master.text.splitlines()[1]
    args = call.await_args
    assert args.args[1] == f"https://127.0.0.1:9888/{camera}/index.m3u8"
    assert args.kwargs["auth"].login == account.username
    assert args.kwargs["auth"].password == account.mtxpassword
    assert args.kwargs["params"] == {"cookieCheck": "1"}
    assert not args.kwargs["allow_redirects"]
    result.text.return_value = f'#EXTM3U\n#EXT-X-MAP:URI="video_init.mp4?session={session_id}"\nvideo_seg0.mp4?session={session_id}\n'
    response = client.get(
        hls + variant + "&_HLS_msn=3&_HLS_part=0&_HLS_skip=YES&pass=ignored"
    )
    assert response.status_code == 200 and session_id not in response.text
    assert call.await_args.kwargs["params"] == {
        "session": session_id,
        "_HLS_msn": "3",
        "_HLS_part": "0",
    }
    assert (
        client.get(hls + variant.replace("session=", "session=bad")).status_code == 403
    )
    assert client.get(hls.replace("phone", "other") + variant).status_code == 403
    account.rmuuid = uuid4()
    assert client.get(hls + variant).status_code == 403
    assert call.await_count == 2


@pytest.fixture
def control(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Use a separate control connection for WebRTC session cleanup."""
    session = MagicMock()
    session.__aenter__.return_value = session
    session.post.return_value.__aenter__.return_value.status = 200
    monkeypatch.setattr(MediaMTXControl, "get_session", lambda self: session)
    return session


def test_upstream_body_errors(
    client: TestClient, app_instance: FastAPI, control: MagicMock
) -> None:
    """Headers can arrive before a truncated playlist or a stalled SDP answer."""
    result = app_instance.state.playback.request.return_value = MagicMock(status=200)
    result.__aenter__.return_value = result
    result.text = AsyncMock(side_effect=aiohttp.ClientPayloadError())
    assert client.get(HLS + "index.m3u8").status_code == 502

    result.status = 201
    result.headers = {"ID": str(uuid4()), "Location": f"/{CAMERA}/whep/{uuid4()}"}
    result.read = AsyncMock(side_effect=TimeoutError())
    response = client.post(
        WHEP, content=b"offer", headers={"Content-Type": "application/sdp"}
    )
    assert response.status_code == 502
    assert control.post.call_args.args == (
        f"/v3/webrtc/sessions/kick/{result.headers['ID']}",
    )
    result.read.assert_awaited_once()


def test_restricted_upstream(client: TestClient, app_instance: FastAPI) -> None:
    """Do not proxy arbitrary URLs, publish endpoints, redirects or raw server errors."""
    for path in ["a/..", "a//b", "//example.org", "u:p@mtx", "a/%2f", "a?b"]:
        assert not valid_path(path)
    assert client.post(WHEP.replace("/whep", "/whip")).status_code == 404
    assert client.get(HLS + "index.html").status_code == 404
    assert client.get(HLS + "segment.mp4").status_code == 403
    too_long = LONG_CAMERA + "a"
    assert client.get(f"{PREFIX}/hls/{too_long}/index.m3u8").status_code == 404
    whep = f"{PREFIX}/whep/{too_long}/whep"
    assert (
        client.post(whep, headers={"Content-Type": "application/sdp"}).status_code
        == 404
    )
    assert client.delete(whep + "/token").status_code == 404
    call = app_instance.state.playback.request
    call.assert_not_awaited()
    result = call.return_value = MagicMock(status=200)
    result.text = AsyncMock(return_value="#EXTM3U\nhttps://example.org/other.m3u8\n")
    assert client.get(HLS + "index.m3u8").status_code == 502
    result.status = 302
    assert client.get(HLS + "index.m3u8").status_code == 502
    result.status = 401
    assert client.get(HLS + "index.m3u8").status_code == 403


@pytest.mark.parametrize(
    "camera", [CAMERA, LONG_CAMERA, CAMERA + "/whep/cam", CAMERA + "/whip/cam"]
)
def test_whep(
    client: TestClient,
    app_instance: FastAPI,
    camera: str,
    control: MagicMock,
) -> None:
    """Post the offer, return a local handle and release only the matching session."""
    whep = f"{PREFIX}/whep/{camera}/whep"
    session_id = str(uuid4())
    call = app_instance.state.playback.request
    result = call.return_value = MagicMock(
        status=201, headers={"ID": session_id, "Location": f"/{camera}/whep/{uuid4()}"}
    )
    result.__aenter__.return_value = result
    result.read = AsyncMock(return_value=b"answer")
    assert client.post(whep, content=b"missing type").status_code == 415
    response = client.post(
        whep, content=b"offer", headers={"Content-Type": "application/sdp"}
    )
    assert response.status_code == 201 and response.content == b"answer"
    location = response.headers["location"]
    assert location.startswith(whep + "/") and session_id not in location
    assert client.delete(location.replace("phone", "other")).status_code == 403
    control.post.assert_not_called()
    assert client.delete(location).status_code == 204
    assert control.post.call_args.args == (f"/v3/webrtc/sessions/kick/{session_id}",)
    control.post.return_value.__aenter__.return_value.status = 404
    assert client.delete(location).status_code == 204
    control.post.return_value.__aenter__.return_value.status = 503
    assert client.delete(location).status_code == 502
    call.assert_awaited_once()


def test_whep_revoked_during_setup(
    client: TestClient,
    account: User,
    app_instance: FastAPI,
    control: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not return the answer if the viewer lost access during negotiation."""
    monkeypatch.setattr(
        User, "by_username", AsyncMock(side_effect=[account, Deleted()])
    )
    result = app_instance.state.playback.request.return_value = MagicMock(
        status=201,
        headers={"ID": str(uuid4()), "Location": f"/{CAMERA}/whep/{uuid4()}"},
    )
    result.__aenter__.return_value = result
    result.read = AsyncMock(return_value=b"answer")
    response = client.post(
        WHEP, content=b"offer", headers={"Content-Type": "application/sdp"}
    )
    assert response.status_code == 403
    assert control.post.call_args.args == (
        f"/v3/webrtc/sessions/kick/{result.headers['ID']}",
    )


def test_warming_camera(account: User) -> None:
    """Remove unplayable startup gaps without changing the first real sequence number."""
    data = (
        "#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:1\n"
        + "#EXT-X-GAP\n#EXTINF:1.00000,\ngap.mp4\n" * 6
    )
    data += f"#EXTINF:1.00000,\nvideo_seg7.mp4?session={uuid4()}\n"
    output = playlist(data, session_key(account, CAMERA, "hls"), None)
    assert "gap.mp4" not in output
    assert "#EXT-X-MEDIA-SEQUENCE:7\n" in output
    assert "video_seg7.mp4?session=" in output
