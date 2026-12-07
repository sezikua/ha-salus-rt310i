"""Async client for the Salus (Arrayent) cloud used by the RT310i thermostat."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import logging
from typing import Any
import xml.etree.ElementTree as ET

import aiohttp

from .const import API_LOGIN_URL, API_V1_URL, READ_TIMEOUT, WRITE_TIMEOUT

_LOGGER = logging.getLogger(__name__)

ERROR_INVALID_LOGIN = 101
ERROR_LOGIN_NOT_FOUND = 102
ERROR_INVALID_TOKEN = 106
ERROR_NOT_ACTIVATED = 181
AUTH_ERRORS = {ERROR_INVALID_LOGIN, ERROR_LOGIN_NOT_FOUND, ERROR_NOT_ACTIVATED}


class SalusError(Exception):
    """Base error of the Salus cloud."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class SalusAuthError(SalusError):
    """Login rejected: wrong e-mail/password or account not activated."""


class SalusConnectionError(SalusError):
    """The cloud could not be reached or answered with garbage."""


@dataclass(frozen=True, slots=True)
class Attribute:
    """One attribute of the device shadow kept by the cloud."""

    value: str
    updated: int  # server epoch milliseconds, 0 if never set


@dataclass(frozen=True, slots=True)
class Device:
    """A thermostat linked to the account."""

    device_id: str
    serial: str
    type_id: str


def hash_password(password: str) -> str:
    """Return the MD5 hex digest the cloud expects instead of the password."""
    return hashlib.md5(password.encode("utf-8")).hexdigest()  # noqa: S324


def legacy_password_hash(password: str) -> str | None:
    """Hash for old accounts, created when only [a-zA-Z0-9] was kept."""
    stripped = "".join(c for c in password if c.isascii() and c.isalnum())
    return hash_password(stripped) if stripped != password else None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def _child_text(element: ET.Element, name: str) -> str | None:
    for child in element:
        if _local(child.tag) == name:
            return child.text
    return None


def _iter_local(root: ET.Element, name: str):
    for element in root.iter():
        if _local(element.tag) == name:
            yield element


def parse_v1(text: str) -> ET.Element:
    """Parse a V1 XML answer and raise SalusError on a fault."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        raise SalusConnectionError(f"Unexpected answer from the Salus cloud: {text[:200]!r}") from err
    for element in root.iter():
        name = _local(element.tag)
        if name == "errorCode":
            code = int((element.text or "0").strip() or 0)
            message = next((e.text for e in _iter_local(root, "errorMessage")), None) or ""
            raise SalusError(f"Salus cloud error {code}: {message}".strip(), code)
        if name in ("faultstring", "Text") and element.text:
            raise SalusError(f"Salus cloud fault: {element.text}")
    return root


def parse_attributes(root: ET.Element) -> dict[str, Attribute]:
    """Turn getDeviceAttributesWithValues into {name: Attribute}."""
    attributes: dict[str, Attribute] = {}
    for item in _iter_local(root, "attrList"):
        name = _child_text(item, "name")
        if not name:
            continue
        try:
            updated = int(_child_text(item, "updTime") or 0)
        except ValueError:
            updated = 0
        attributes[name] = Attribute(_child_text(item, "value") or "", updated)
    return attributes


class SalusApi:
    """Session-holding client. Re-logs in transparently when the token expires."""

    def __init__(self, session: aiohttp.ClientSession, username: str, password_hash: str) -> None:
        self._session = session
        self._username = username
        self._password_hash = password_hash
        self._token: str | None = None
        self.user_id: str | None = None
        self._login_lock = asyncio.Lock()

    async def login(self) -> str:
        """Log in and return the user id."""
        payload = {"username": self._username, "password": self._password_hash}
        try:
            async with self._session.post(
                API_LOGIN_URL, json=payload, timeout=aiohttp.ClientTimeout(total=READ_TIMEOUT)
            ) as resp:
                text = await resp.text()
                try:
                    data: dict[str, Any] = await resp.json(content_type=None)
                except ValueError as err:
                    raise SalusConnectionError(f"Unexpected login answer (HTTP {resp.status}): {text[:200]!r}") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SalusConnectionError(f"Cannot reach the Salus cloud: {err}") from err

        code = data.get("errorCode", data.get("ErrorCode"))
        if code is not None or "securityToken" not in data:
            message = data.get("errorMessage", data.get("ErrorMessage", "login failed"))
            code = int(code) if code is not None else None
            if code in AUTH_ERRORS or code is None:
                raise SalusAuthError(f"Login failed ({code}): {message}", code)
            raise SalusError(f"Login failed ({code}): {message}", code)

        self._token = data["securityToken"]
        self.user_id = str(data["userId"])
        return self.user_id

    async def _call(self, method: str, params: dict[str, str], timeout: float = READ_TIMEOUT) -> ET.Element:
        for attempt in (1, 2):
            if self._token is None:
                async with self._login_lock:
                    if self._token is None:
                        await self.login()
            token = self._token
            try:
                async with self._session.post(
                    API_V1_URL + method,
                    data={**params, "secToken": token},
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as resp:
                    text = await resp.text()
            except (aiohttp.ClientError, TimeoutError) as err:
                raise SalusConnectionError(f"{method} failed: {err}") from err
            try:
                return parse_v1(text)
            except SalusError as err:
                if err.code == ERROR_INVALID_TOKEN and attempt == 1:
                    _LOGGER.debug("Security token expired, logging in again")
                    if self._token == token:
                        self._token = None
                    continue
                raise
        raise SalusError("Unreachable")

    async def get_devices(self) -> list[Device]:
        if self.user_id is None:
            await self.login()
        root = await self._call("getDeviceList", {"userId": str(self.user_id)})
        devices = []
        for item in _iter_local(root, "devList"):
            device_id = _child_text(item, "devId")
            if device_id:
                devices.append(
                    Device(
                        device_id=device_id,
                        serial=_child_text(item, "devName") or device_id,
                        type_id=_child_text(item, "typeId") or "",
                    )
                )
        return devices

    async def get_attributes(self, device: Device) -> tuple[dict[str, Attribute], bool]:
        """Return the device shadow and whether the device is online."""
        params = {"devId": device.device_id}
        if device.type_id:
            params["deviceTypeId"] = device.type_id
        root = await self._call("getDeviceAttributesWithValues", params)
        attributes = parse_attributes(root)
        presence = next((e.text for e in _iter_local(root, "presenceInfo")), None)
        if presence is None:
            presence = attributes.get("online", Attribute("", 0)).value
        return attributes, presence.strip() == "1"

    async def set_attributes(self, device: Device, values: dict[str, str | int]) -> None:
        """Write attributes in one request. The cloud accepts them before the thermostat does."""
        params = {"devId": device.device_id}
        for index, (name, value) in enumerate(values.items(), start=1):
            params[f"name{index}"] = name
            params[f"value{index}"] = str(value)
        root = await self._call("setMultiDeviceAttributes2", params, timeout=WRITE_TIMEOUT)
        ret_code = next((e.text for e in _iter_local(root, "retCode")), "0")
        if (ret_code or "0").strip() != "0":
            raise SalusError(f"Write rejected by the Salus cloud (retCode {ret_code})")
