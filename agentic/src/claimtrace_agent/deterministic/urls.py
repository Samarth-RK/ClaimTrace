"""URL helpers (DESIGN §12.8): canonicalisation, tracking strip, SSRF checks. Pure: DNS
resolution lives in search/fetch.py, which passes resolved IPs in. v1 reference:
C:/Claude/ClaimTrace/app/utils/serper.py (strip_tracking_params)."""

import ipaddress
from collections.abc import Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from claimtrace_agent.errors import FetchBlocked

_TRACKING_EXACT = frozenset({"fbclid", "gclid", "ref", "mc_cid", "mc_eid"})
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_ALLOWED_PORTS = frozenset({None, 80, 443})
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_ULA = ipaddress.ip_network("fc00::/7")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _is_tracking(key: str) -> bool:
    k = key.lower()
    return k.startswith("utm_") or k in _TRACKING_EXACT


# DESIGN §11.1 / §12.8 — remove tracking query params, keep everything else as-is.
# v1: serper.strip_tracking_params.
def strip_tracking_params(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not parts.query:
        return url
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _is_tracking(k)]
    return urlunsplit(parts._replace(query=urlencode(kept, doseq=True)))


# DESIGN §12.8 — lowercase scheme+host, drop fragment, drop tracking params, drop default
# port, strip trailing "/" except root (an empty path is the root "/").
def canonicalize_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return url.strip()
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    netloc = host
    if parts.username is not None:
        cred = parts.username + (f":{parts.password}" if parts.password is not None else "")
        netloc = f"{cred}@{netloc}"
    if port is not None and _DEFAULT_PORTS.get(scheme) != port:
        netloc = f"{netloc}:{port}"
    query = ""
    if parts.query:
        kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _is_tracking(k)]
        query = urlencode(kept, doseq=True)
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, query, ""))


# DESIGN §12.8
def is_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme.lower() in _ALLOWED_SCHEMES and bool(parts.hostname)


# DESIGN §12.8 — not private/loopback/link-local/multicast/reserved/unspecified; not CGNAT
# 100.64/10; not ULA fc00::/7; IPv4-mapped (and 6to4-style compat) v6 checked as v4.
def is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address):
        mapped = addr.ipv4_mapped or addr.sixtofour
        if mapped is not None:
            return is_public_ip(str(mapped))
        if addr in _ULA:
            return False
    elif addr in _CGNAT:
        return False
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or _is_site_local(addr)
    )


def _is_site_local(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return isinstance(addr, ipaddress.IPv6Address) and addr.is_site_local


# DESIGN §12.8 / §11.4 — the resolution-independent part of check_url_allowed: scheme http(s),
# port ∈ {None, 80, 443}, no userinfo, a host. Run before DNS so e.g. file:// never resolves.
def check_url_shape(url: str) -> None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise FetchBlocked("malformed URL") from exc
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise FetchBlocked("scheme not allowed")
    if port not in _ALLOWED_PORTS:
        raise FetchBlocked("port not allowed")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise FetchBlocked("credentials in URL not allowed")
    if not parts.hostname:
        raise FetchBlocked("missing host")


# DESIGN §12.8 / §11.4 — raises FetchBlocked unless the URL shape is allowed and there is
# ≥ 1 resolved IP and every resolved IP is public.
def check_url_allowed(url: str, resolved_ips: Sequence[str]) -> None:
    check_url_shape(url)
    if not resolved_ips:
        raise FetchBlocked("host did not resolve")
    for ip in resolved_ips:
        if not is_public_ip(ip):
            raise FetchBlocked("host resolves to a non-public address")


# DESIGN §11.4 — literal-IP hosts are checked directly (no DNS); returns the IP or None.
def literal_ip_host(url: str) -> str | None:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None
