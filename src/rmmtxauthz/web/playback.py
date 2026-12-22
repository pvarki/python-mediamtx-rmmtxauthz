"""Authenticated, read-only MediaMTX playback on the consuming application's origin."""

import base64
import hmac
import re
import ssl
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Annotated
from urllib.parse import urlsplit

import aiohttp
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from libpvarki.middleware import MTLSHeader
from libpvarki.mtlshelp.context import get_ca_context
from starlette.config import Config
from starlette.responses import StreamingResponse

from ..config import RMMTXSettings
from ..db.errors import NotFound
from ..db.user import User
from ..mediamtx import MediaMTXControl

playback_router = APIRouter(dependencies=[Depends(MTLSHeader(auto_error=True))])
MTLS = Config()
PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
SEGMENT = re.compile(r"(?!\.{1,2}$)[a-zA-Z0-9._~-]+")
HLS_FILE = re.compile(r"[a-zA-Z0-9_-]+\.(?:m3u8|mp4|ts)")
SESSION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
URI = re.compile(r'(?m)^(?!#)(\S+)|\bURI="([^"]*)"')


@contextmanager
def mediamtx_errors() -> Iterator[None]:
    """Report a failed MediaMTX request or response read as a gateway error."""
    try:
        yield
    except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError) as exc:
        raise HTTPException(502) from exc


def playback_session() -> aiohttp.ClientSession:
    """Share TLS connections, never the control API's credentials or viewers' cookies."""
    return aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(
            ssl=get_ca_context(ssl.Purpose.SERVER_AUTH), limit=256
        ),
        cookie_jar=aiohttp.DummyCookieJar(),
        timeout=aiohttp.ClientTimeout(total=30, sock_connect=5),
    )


async def viewer(request: Request) -> User:
    """Use the same active account and read permissions as direct MediaMTX playback."""
    # MTLSHeader also accepts direct certificates and lateral mesh peers on legacy routes.
    peers = request.headers.getlist(
        MTLS("MTLS_L5D_HEADER_NAME", default="l5d-client-id")
    )
    trusted = MTLS("MTLS_TRUSTED_INGRESS_IDENTITIES", default="").split(",")
    callsign = request.state.mtlsdn.get("CN")
    if (
        not MTLS("MTLS_TRUST_L5D", cast=bool, default=False)
        or len(peers) != 1
        or peers[0] not in {peer.strip() for peer in trusted if peer.strip()}
        or not callsign
        or not callsign.strip()
        or "," in callsign
        or request.headers.getlist("Callsign-Valid") != ["true"]
        or request.headers.getlist("Callsign") != [callsign]
    ):
        raise HTTPException(403)
    try:
        return await User.by_username(callsign)
    except NotFound as exc:
        raise HTTPException(403) from exc


Viewer = Annotated[User, Depends(viewer)]


def valid_path(path: str) -> bool:
    """Accept MediaMTX path components, never URL syntax or dot segments."""
    return len(path) <= 512 and all(SEGMENT.fullmatch(part) for part in path.split("/"))


@playback_router.get("/streams")
async def streams(user: Viewer, response: Response) -> list[str]:
    """All active RM users may read all paths under check_rmuser's read policy."""
    response.headers.update(PRIVATE)
    with mediamtx_errors():
        paths = await MediaMTXControl.singleton().list_paths()
    return sorted(
        item["name"]
        for item in paths
        if item.get("online", item.get("ready")) and valid_path(item["name"])
    )


def session_key(user: User, path: str, protocol: str) -> Fernet:
    """Bind upstream session handles to one viewer, protocol and path across workers."""
    secret = RMMTXSettings.singleton().api_password
    if not secret or secret == "CHANGEME":  # pragma: allowlist secret # nosec
        raise HTTPException(503)
    context = f"playback/{user.rmuuid}/{protocol}/{path}".encode()
    return Fernet(
        base64.urlsafe_b64encode(hmac.digest(secret.encode(), context, "sha256"))
    )


def open_session(key: Fernet, token: str) -> str:
    """Never accept upstream session IDs supplied directly by a client."""
    try:
        return key.decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(403) from exc


async def upstream(
    request: Request,
    user: User,
    protocol: str,
    path: str,
    params: dict[str, str],
    body: bytes | None = None,
) -> aiohttp.ClientResponse:
    """Only reach the colocated MediaMTX listeners, verifying their configured TLS name."""
    config = RMMTXSettings.singleton()
    listener = config.protocols.get(protocol)
    if not listener:
        raise HTTPException(404)
    headers = {"Content-Type": request.headers["content-type"]} if body else {}
    if "range" in request.headers and protocol == "hls":
        headers["Range"] = request.headers["range"]
    client: aiohttp.ClientSession = request.app.state.playback
    with mediamtx_errors():
        result = await client.request(
            request.method,
            f"https://127.0.0.1:{listener.port}/{path}",
            server_hostname=urlsplit(config.api_url).hostname,
            auth=aiohttp.BasicAuth(user.username, user.mtxpassword),
            params=params,
            data=body,
            headers=headers,
            allow_redirects=False,
        )
    if result.status not in (200, 201, 204, 206):
        result.release()
        if result.status in (401, 403):
            raise HTTPException(403)
        raise HTTPException(
            result.status if result.status in (400, 404, 416, 429, 503) else 502
        )
    return result


def playlist(text: str, key: Fernet, token: str | None) -> str:
    """Allow only relative MediaMTX assets and replace upstream session IDs."""
    if not text.startswith("#EXTM3U"):
        raise HTTPException(502)

    # Chromium fetches MediaMTX's leading gap placeholders as real segments at startup.
    text, gaps = re.subn(r"#EXT-X-GAP\n#EXTINF:[^\n]+\ngap\.mp4\n", "", text)
    if gaps:
        text = re.sub(
            r"(?<=#EXT-X-MEDIA-SEQUENCE:)\d+", lambda m: str(int(m[0]) + gaps), text
        )

    def replace(match: re.Match[str]) -> str:
        nonlocal token
        uri = match[1] or match[2]
        name, _, query = uri.partition("?session=")
        if not HLS_FILE.fullmatch(name) or not SESSION.fullmatch(query):
            raise HTTPException(502)
        if token is None:
            token = key.encrypt(query.encode()).decode()
        return match[0].replace(query, token)

    return URI.sub(replace, text)


async def chunks(result: aiohttp.ClientResponse) -> AsyncIterator[bytes]:
    """Release the upstream connection even when a viewer changes cameras."""
    async with result:
        async for chunk in result.content.iter_chunked(65536):
            yield chunk


@playback_router.get("/hls/{stream:path}/{filename}")
async def hls(request: Request, user: Viewer, stream: str, filename: str) -> Response:
    """Read playlists, low-latency updates, initialization data and media segments."""
    if not valid_path(stream) or not HLS_FILE.fullmatch(filename):
        raise HTTPException(404)
    key = session_key(user, stream, "hls")
    token = request.query_params.get("session")
    if filename == "index.m3u8":
        params = {"cookieCheck": "1"}
        token = None
    elif token:
        params = {"session": open_session(key, token)}
        # Delta playlists can skip startup gaps that we removed from the previous playlist.
        for name in ("_HLS_msn", "_HLS_part"):
            if name in request.query_params:
                value = request.query_params[name]
                if not re.fullmatch(r"[0-9]{1,20}", value):
                    raise HTTPException(400)
                params[name] = value
    else:
        raise HTTPException(403)
    result = await upstream(request, user, "hls", f"{stream}/{filename}", params)
    if filename.endswith(".m3u8"):
        async with result:
            with mediamtx_errors():
                content = playlist(await result.text(), key, token)
            return Response(
                content, headers=PRIVATE, media_type="application/vnd.apple.mpegurl"
            )
    headers = {
        name: result.headers[name]
        for name in ("Content-Range", "Accept-Ranges")
        if name in result.headers
    }
    return StreamingResponse(
        chunks(result),
        status_code=result.status,
        headers=PRIVATE | headers,
        media_type=result.content_type,
    )


async def stop_webrtc(session_id: str) -> None:
    """Stop by ID because MediaMTX can mistake /whep/ in a stream name for the endpoint."""
    with mediamtx_errors():
        async with MediaMTXControl.singleton().get_session() as session:
            async with session.post(
                f"/v3/webrtc/sessions/kick/{session_id}",
                timeout=aiohttp.ClientTimeout(total=10),
                raise_for_status=False,
                allow_redirects=False,
            ) as resp:
                if resp.status not in (200, 404):
                    raise HTTPException(502)


@playback_router.post("/whep/{stream:path}/whep")
async def whep(request: Request, user: Viewer, stream: str) -> Response:
    """Exchange the player's complete SDP offer. Never expose a WHIP publish route."""
    if request.headers.get("content-type", "").split(";")[0] != "application/sdp":
        raise HTTPException(415)
    if not valid_path(stream):
        raise HTTPException(404)
    offer = bytearray()
    async for chunk in request.stream():
        if len(offer) + len(chunk) > 65536:
            raise HTTPException(413)
        offer.extend(chunk)
    key = session_key(user, stream, "webrtc")
    async with await upstream(
        request, user, "webrtc", f"{stream}/whep", {}, bytes(offer)
    ) as result:
        session_id = result.headers.get("ID", "")
        if result.status != 201 or not SESSION.fullmatch(session_id):
            raise HTTPException(502)
        try:
            with mediamtx_errors():
                answer = await result.read()
            # Revocation can finish before MediaMTX associates the session with its viewer.
            await viewer(request)
        except HTTPException:
            await stop_webrtc(session_id)
            raise
        token = key.encrypt(session_id.encode()).decode()
        headers = PRIVATE | {"Location": f"{request.url.path}/{token}"}
        return Response(
            answer,
            status_code=201,
            headers=headers,
            media_type="application/sdp",
        )


@playback_router.delete("/whep/{stream:path}/whep/{token}")
async def close_whep(user: Viewer, stream: str, token: str) -> Response:
    """Release a WHEP session owned by this viewer."""
    if not valid_path(stream):
        raise HTTPException(404)
    session_id = open_session(session_key(user, stream, "webrtc"), token)
    await stop_webrtc(session_id)
    return Response(status_code=204, headers=PRIVATE)
