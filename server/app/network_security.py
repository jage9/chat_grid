"""Helpers for browser-origin policy and SSRF-safe outbound URL handling."""

from __future__ import annotations

import ipaddress
import socket
import ssl
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from urllib.parse import urljoin, urlsplit, urlunsplit

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class MediaResolutionError(ValueError):
    """Describe an audio host that DNS could not resolve."""


class _PublicHTTPConnection(HTTPConnection):
    """Connect to an already validated public address."""

    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self.address = address

    def connect(self) -> None:
        """Dial the checked address while preserving the requested Host header."""
        self.sock = socket.create_connection((self.address, self.port), self.timeout)


class _PublicHTTPSConnection(HTTPSConnection):
    """Connect to a checked public address with original-host TLS verification."""

    def __init__(self, host: str, port: int, address: str, timeout: float):
        self.verified_context = ssl.create_default_context()
        super().__init__(
            host, port=port, timeout=timeout, context=self.verified_context
        )
        self.address = address

    def connect(self) -> None:
        """Dial the checked address and verify the certificate against the URL host."""
        tcp = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self.verified_context.wrap_socket(
                tcp, server_hostname=self.host
            )
        except BaseException:
            tcp.close()
            raise


def _format_host(host: str) -> str:
    """Return one hostname/IP suitable for URL netloc reconstruction."""

    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def _normalize_netloc(parts) -> str:
    """Rebuild one normalized netloc from parsed URL parts."""

    if not parts.hostname:
        raise ValueError("host is required")
    netloc = _format_host(parts.hostname.lower())
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return netloc


def normalize_origin(value: str, *, field_name: str = "origin") -> str:
    """Validate and normalize one browser origin string."""

    text = value.strip()
    if not text:
        raise ValueError(f"{field_name} must not be empty.")
    try:
        parts = urlsplit(text)
        netloc = _normalize_netloc(parts)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid http/https origin.") from exc

    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"{field_name} must use http or https.")
    if parts.username is not None or parts.password is not None:
        raise ValueError(f"{field_name} must not include credentials.")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise ValueError(f"{field_name} must not include path, query, or fragment.")
    return urlunsplit((scheme, netloc, "", "", ""))


def _resolve_host_ips(host: str) -> set[IpAddress]:
    """Resolve one hostname or IP literal to concrete IP addresses."""

    try:
        return {ipaddress.ip_address(host)}
    except ValueError:
        pass

    resolved: set[IpAddress] = set()
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise MediaResolutionError("DNS resolution failed.") from exc
    for family, _type, _proto, _canonname, sockaddr in infos:
        if family == socket.AF_INET:
            resolved.add(ipaddress.ip_address(sockaddr[0]))
        elif family == socket.AF_INET6:
            resolved.add(ipaddress.ip_address(sockaddr[0]))
    if not resolved:
        raise MediaResolutionError("DNS resolution failed.")
    return resolved


def _ensure_public_ips(addresses: Iterable[IpAddress], *, field_name: str) -> None:
    """Reject non-public IP addresses for SSRF-sensitive outbound requests."""

    for address in addresses:
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise ValueError(f"{field_name} must resolve to a public IP address.")


def validate_public_media_url(value: str, *, field_name: str = "url") -> str:
    """Validate and normalize one public http/https media URL."""

    text = value.strip()
    if not text:
        return ""

    text, _ = _public_media_target(text, field_name)
    return text


def _public_media_target(text: str, field_name: str) -> tuple[str, str]:
    try:
        parts = urlsplit(text)
        netloc = _normalize_netloc(parts)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid http/https URL.") from exc

    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"{field_name} must use http or https.")
    if parts.username is not None or parts.password is not None:
        raise ValueError(f"{field_name} must not include credentials.")
    addresses = _resolve_host_ips(parts.hostname or "")
    _ensure_public_ips(addresses, field_name=field_name)
    # Prefer IPv4 on deployments that have DNS for both families with IPv4 egress.
    address = min(addresses, key=lambda value: (value.version, int(value)))
    return urlunsplit((scheme, netloc, parts.path, parts.query, parts.fragment)), str(
        address
    )


def validate_media_reference(value: str, *, field_name: str = "url") -> str:
    """Validate one media reference as either a public URL or a site-relative path."""

    text = value.strip()
    if not text:
        return ""
    parts = urlsplit(text)
    if parts.scheme:
        return validate_public_media_url(text, field_name=field_name)
    if parts.netloc:
        raise ValueError(f"{field_name} must use http or https when specifying a host.")
    if not text.startswith("/"):
        raise ValueError(
            f"{field_name} must be an absolute http/https URL or site-relative path."
        )
    return text


@contextmanager
def open_validated_public_url(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 6.0,
    max_redirects: int = 5,
    allow_http: bool = True,
) -> Iterator[tuple[str, HTTPResponse]]:
    """Open one public media URL while revalidating each redirect target."""

    current_url = url.strip()
    request_headers = headers or {}
    for redirect_count in range(max_redirects + 1):
        parts = urlsplit(current_url)
        if not allow_http and parts.scheme.lower() != "https":
            raise ValueError("Sound links and their redirects must use HTTPS.")
        current_url, address = _public_media_target(current_url, "Media URL")
        parts = urlsplit(current_url)
        host = parts.hostname or ""
        connection: HTTPConnection
        if parts.scheme == "https":
            connection = _PublicHTTPSConnection(
                host, parts.port or 443, address, timeout
            )
        else:
            connection = _PublicHTTPConnection(host, parts.port or 80, address, timeout)
        try:
            path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
            connection.request("GET", path, headers=request_headers)
            with connection.getresponse() as response:
                if 300 <= response.status < 400:
                    if redirect_count >= max_redirects:
                        raise ValueError("Too many redirects.")
                    location = str(response.headers.get("Location") or "").strip()
                    if not location:
                        raise ValueError("Redirect location missing or invalid.")
                    current_url = urljoin(current_url, location)
                    continue
                yield current_url, response
                return
        finally:
            connection.close()
    raise ValueError("Too many redirects.")
