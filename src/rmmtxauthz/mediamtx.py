"""MediaMTX control API abstraction"""

import asyncio
import logging
import ssl
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Optional
from uuid import UUID

import aiohttp
from libpvarki.mtlshelp.context import get_ca_context

from .config import RMMTXSettings

LOGGER = logging.getLogger(__name__)

SESSION_ENDPOINTS = (
    "hls/sessions",
    "webrtc/sessions",
    "rtsp/sessions",
    "rtsps/sessions",
    "rtmp/conns",
    "rtmps/conns",
    "srt/conns",
    "moq/sessions",
)


async def _disconnect(
    session: aiohttp.ClientSession, endpoint: str, username: str
) -> bool:
    """Return whether the listener exists. Collect IDs before kicks shift pages."""
    timeout = aiohttp.ClientTimeout(total=10)
    ids: list[UUID] = []
    page = 0
    while True:
        async with session.get(
            f"/v3/{endpoint}/list",
            params={"itemsPerPage": 1000, "page": page},
            timeout=timeout,
            raise_for_status=False,
            allow_redirects=False,
        ) as resp:
            if resp.status == 404 and page == 0:  # MediaMTX omits disabled listeners.
                return False
            if resp.status != 200:
                raise aiohttp.ClientError(f"{endpoint} list failed: {resp.status}")
            payload = await resp.json()
        ids.extend(
            UUID(item["id"]) for item in payload["items"] if item["user"] == username
        )
        page += 1
        if page >= payload["pageCount"] or not payload["items"]:
            break

    failure = None
    for session_id in ids:
        try:
            async with session.post(
                f"/v3/{endpoint}/kick/{session_id}",
                timeout=timeout,
                raise_for_status=False,
                allow_redirects=False,
            ) as resp:
                if resp.status not in (200, 404):  # Already disconnected.
                    raise aiohttp.ClientError(f"{endpoint} kick failed: {resp.status}")
        except (aiohttp.ClientError, TimeoutError) as exc:
            failure = exc
    if failure:
        raise failure
    return True


@dataclass
class MediaMTXControl:
    """MediaMTX control API abstraction"""

    _singleton: ClassVar[Optional["MediaMTXControl"]] = None

    @classmethod
    def singleton(cls) -> "MediaMTXControl":
        """Return singleton"""
        if not MediaMTXControl._singleton:
            MediaMTXControl._singleton = MediaMTXControl()
        return MediaMTXControl._singleton

    def get_session(self) -> aiohttp.ClientSession:
        """Get session"""
        cnf = RMMTXSettings.singleton()
        auth = aiohttp.BasicAuth(login=cnf.api_username, password=cnf.api_password)
        cadir = Path("/ca_public")
        if cadir.is_dir():
            ctx = get_ca_context(ssl.Purpose.SERVER_AUTH, cadir)
            conn = aiohttp.TCPConnector(ssl=ctx)
            return aiohttp.ClientSession(
                connector=conn, auth=auth, base_url=cnf.api_url, raise_for_status=True
            )
        # Fallback
        return aiohttp.ClientSession(
            auth=auth, base_url=cnf.api_url, raise_for_status=True
        )

    async def disconnect_user(self, username: str) -> None:
        """Try every listener even if one fails. Include readers and publishers."""
        if not username:
            raise ValueError("A username is required to disconnect sessions")
        async with self.get_session() as session:
            results = await asyncio.gather(
                *(
                    _disconnect(session, endpoint, username)
                    for endpoint in SESSION_ENDPOINTS
                ),
                return_exceptions=True,
            )
        for result in results:
            if isinstance(result, BaseException):
                raise result
        if not any(results):
            raise aiohttp.ClientError("No MediaMTX session endpoints available")

    async def ensure_srt_pass(self) -> bool:
        """Ensure SRT password for authentication is set to server config"""
        cnf = RMMTXSettings.singleton()
        if cnf.srt_read_password == "CHANGEME":  # pragma: allowlist secret #nosec
            raise ValueError("SRT read password must not be default")
        if cnf.srt_pub_password == "CHANGEME":  # pragma: allowlist secret #nosec
            raise ValueError("SRT pub password must not be default")
        if cnf.srt_pub_password == cnf.srt_read_password:
            raise ValueError("SRT read and publish password must be different")
        async with self.get_session() as session:
            resp = await session.patch(
                "/v3/config/pathdefaults/patch",
                json={
                    "srtPublishPassphrase": cnf.srt_pub_password,
                    "srtReadPassphrase": cnf.srt_read_password,
                },
                raise_for_status=False,
            )
            if resp.status != 200:
                payload = await resp.json()
                LOGGER.error("Patch failed: %s", payload)
                return False
            resp = await session.get("/v3/config/pathdefaults/get")
            cfg = await resp.json()
            # MediaMTX 1.22 redacts configured passphrases. The marker confirms
            # presence, so only the successful PATCH acknowledges the new values.
            if cfg.get("srtPublishPassphrase") not in (
                cnf.srt_pub_password,
                "<redacted>",
            ):
                LOGGER.error("Read back srtPublishPassphrase not what we expect")
                return False
            if cfg.get("srtReadPassphrase") not in (
                cnf.srt_read_password,
                "<redacted>",
            ):
                LOGGER.error("Read back srtReadPassphrase not what we expect")
                return False
            return True

    async def list_paths(self) -> list[dict[str, Any]]:
        """Read path metadata without building credential-bearing playback URLs."""
        items = []
        async with self.get_session() as session:
            page = 0
            while True:
                async with session.get(
                    "/v3/paths/list",
                    params={"itemsPerPage": 1000, "page": page},
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    payload = await resp.json()
                items.extend(payload["items"])
                page += 1
                if page >= payload["pageCount"] or not payload["items"]:
                    return items

    async def get_paths(
        self, username: str, password: str = ""
    ) -> Sequence[dict[str, Any]]:
        """Get active paths and generate their corresponding urls for each protocol
        insert_credentials MUST be in format: username:password@"""
        ret = []
        cnf = RMMTXSettings.singleton()
        for plitem in await self.list_paths():
            path = f"/{plitem['name']}"
            item = {
                "path": path,
                "urls": {},
            }
            for pname, pinfo in cnf.protocols.items():
                if pname == "rtmps":
                    url = f"{pinfo.proto}://{cnf.mtx_address}:{pinfo.port}{path}?user={username}&pass={password}"
                elif pname == "srt":
                    clean_path = path.lstrip("/")
                    url = (
                        f"{pinfo.proto}://{cnf.mtx_address}:{pinfo.port}"
                        f"?streamid=read:{clean_path}:{username}:{password}&passphrase={cnf.srt_read_password}"
                    )
                else:
                    url = f"{pinfo.proto}://{username}:{password}@{cnf.mtx_address}:{pinfo.port}{path}"
                item["urls"][pname] = url  # type: ignore[index]
            ret.append(item)
        return ret
