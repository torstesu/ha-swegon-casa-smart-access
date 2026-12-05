"""Local JSON-RPC client for the Swegon CASA Smart Access module."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import ssl
from typing import Any
from urllib.parse import urlencode

import aiohttp

from .objects import (
    CHUNK_SIZE,
    DISCOVERY_MAX_ID,
    PROP_OBJECT_NAME,
    PROP_PRESENT_VALUE,
    ProtocolError,
    chunks,
    parse_objects,
    read_payload,
    write_errors,
    write_payload,
)

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=15)


class SwegonError(Exception):
    """Base error for the Smart Access client."""


class CannotConnect(SwegonError):
    """The module could not be reached or answered unexpectedly."""


class InvalidAuth(SwegonError):
    """The module rejected the username or password."""


class CertificateMismatch(SwegonError):
    """The module presented a different certificate than the pinned one."""


class WriteRejected(SwegonError):
    """The module did not accept a write."""


async def async_fetch_fingerprint(host: str, port: int = 443) -> str:
    """Return the SHA-256 fingerprint of the module's TLS certificate.

    The module uses a self-signed certificate, so it cannot be verified
    against a CA. Instead the fingerprint is recorded once (trust on first
    use) and every later connection must present the same certificate.
    """
    # A bare context: create_default_context() loads the CA store, which is
    # blocking I/O in the event loop and not needed for a pinned certificate.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        _reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=context), timeout=10
        )
    except (TimeoutError, OSError) as err:
        raise CannotConnect(f"Cannot reach {host}:{port}: {err}") from err
    try:
        ssl_object = writer.get_extra_info("ssl_object")
        der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
        if not der:
            raise CannotConnect("The module did not present a certificate")
        return hashlib.sha256(der).hexdigest()
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except (OSError, ssl.SSLError):
            pass


class SwegonCasaApi:
    """Session-reusing client. Logs in only when the session has expired."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        username: str,
        password: str,
        fingerprint: str | None,
    ) -> None:
        self._session = session
        self.host = host
        self._base = f"https://{host}"
        self._username = username
        self._password = password
        self._ssl: aiohttp.Fingerprint | bool = (
            aiohttp.Fingerprint(bytes.fromhex(fingerprint)) if fingerprint else False
        )
        # aiohttp's cookie jar ignores cookies for IP addresses, so the
        # session cookie is kept here and sent explicitly.
        self._cookies: dict[str, str] = {}
        self._logged_in = False
        self._lock = asyncio.Lock()

    async def _post(
        self, path: str, body: str, headers: dict[str, str] | None = None
    ) -> tuple[int, Any]:
        # The module closes idle connections without notice, so a pooled
        # keep-alive connection is often dead. Ask for a fresh connection per
        # request and retry when the server drops it anyway.
        request_headers = {"Connection": "close", **(headers or {})}
        for attempt in range(1, 4):
            try:
                return await self._post_once(path, body, request_headers)
            except aiohttp.ClientConnectionError as err:
                # Covers a dropped connection and "broken pipe". Writes set an
                # absolute value, so sending one again is safe.
                if attempt == 3:
                    raise CannotConnect(
                        f"Request to {path} failed: the module closed the connection"
                    ) from err
                _LOGGER.debug("Connection lost on %s (attempt %d): %r", path, attempt, err)
                await asyncio.sleep(0.5 * attempt)
        raise CannotConnect(f"Request to {path} failed")

    async def _post_once(
        self, path: str, body: str, headers: dict[str, str]
    ) -> tuple[int, Any]:
        try:
            async with self._session.post(
                f"{self._base}{path}",
                data=body,
                headers=headers,
                cookies=self._cookies,
                ssl=self._ssl,
                timeout=TIMEOUT,
                allow_redirects=False,
            ) as response:
                for name, morsel in response.cookies.items():
                    self._cookies[name] = morsel.value
                try:
                    payload = await response.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    payload = None
                return response.status, payload
        except aiohttp.ServerFingerprintMismatch as err:
            raise CertificateMismatch(
                "The module's TLS certificate has changed since it was trusted"
            ) from err
        except aiohttp.ClientConnectionError:
            raise
        except (TimeoutError, aiohttp.ClientError) as err:
            raise CannotConnect(f"Request to {path} failed: {err!r}") from err

    async def async_login(self) -> None:
        """Log in and keep the session cookie."""
        body = urlencode({"username": self._username, "password": self._password})
        status, _ = await self._post(
            "/handle_login",
            body,
            {"Content-Type": "application/x-www-form-urlencoded"},
        )
        if status not in (200, 401, 403, 535):
            # Older module firmware was only tested with a text/plain body.
            status, _ = await self._post("/handle_login", body)
        if status in (401, 403, 535):
            raise InvalidAuth(f"Login rejected with status {status}")
        if status != 200:
            raise CannotConnect(f"Login failed with status {status}")
        self._logged_in = True

    async def _rpc(self, body: str) -> Any:
        """Send a JSON-RPC request, logging in again once if needed."""
        async with self._lock:
            for attempt in (1, 2):
                if not self._logged_in:
                    await self.async_login()
                status, payload = await self._post("/api", body)
                if status == 200 and isinstance(payload, dict):
                    if not payload.get("error") or attempt == 2:
                        return payload
                    # An expired session may be reported as a JSON-RPC error.
                    _LOGGER.debug("API error %s, logging in again", payload["error"])
                    self._logged_in = False
                    self._cookies.clear()
                    continue
                if attempt == 1 and (status in (401, 403) or 300 <= status < 400
                                     or payload is None):
                    _LOGGER.debug("Session not accepted (status %s), logging in", status)
                    self._logged_in = False
                    self._cookies.clear()
                    continue
                raise CannotConnect(f"API request failed with status {status}")
        raise CannotConnect("API request failed after login")

    async def async_read(
        self, object_ids: list[str], properties: tuple[str, ...] = (PROP_PRESENT_VALUE,)
    ) -> dict[str, dict[str, Any]]:
        """Read properties for many objects, chunked."""
        result: dict[str, dict[str, Any]] = {}
        for part in chunks(object_ids, CHUNK_SIZE):
            payload = await self._rpc(read_payload(part, properties))
            try:
                result.update(parse_objects(payload))
            except ProtocolError as err:
                raise CannotConnect(str(err)) from err
        return result

    async def async_discover(self, max_id: int = DISCOVERY_MAX_ID) -> dict[str, str]:
        """Return {object_id: object_name} for every named object."""
        ids = [str(n) for n in range(1, max_id + 1)]
        values = await self.async_read(ids, (PROP_OBJECT_NAME,))
        return {
            oid: props[PROP_OBJECT_NAME]
            for oid, props in values.items()
            if isinstance(props.get(PROP_OBJECT_NAME), str)
            and props[PROP_OBJECT_NAME]
        }

    async def async_write(self, object_id: str, value: float | int) -> None:
        """Write a present value and check that the module accepted it."""
        payload = await self._rpc(write_payload(object_id, value))
        error = write_errors(payload, object_id)
        if error:
            raise WriteRejected(f"Write of {value} to object {object_id}: {error}")
