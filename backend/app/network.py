"""Network helpers shared by provider adapters.

Read-only requests may be retried within strict bounds.  StepFun can also bind
its direct connection to a real Windows adapter so an active Wintun/Xray
default route does not silently turn an application-level direct connection
back into a tunnel connection.
"""
import asyncio
import ctypes
import ipaddress
import os
import socket
import ssl
from ctypes import wintypes

import httpx

RETRY_DELAYS = (1.0, 2.0, 4.0)
NETWORK_FAILURES = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)

_SOURCE_CACHE = {}


def _valid_ipv4(value):
    try:
        address = ipaddress.ip_address(value)
    except (TypeError, ValueError):
        return False
    return address.version == 4 and not address.is_loopback and not address.is_link_local and not address.is_unspecified


def _windows_physical_ipv4s():
    """Return IPv4 addresses on Windows adapters that have a real gateway.

    ``GetAdaptersInfo`` is intentionally used instead of the routing table:
    when Xray TUN is active, the best/default route is the tunnel itself.  We
    need the underlying Ethernet/Wi-Fi adapter and its source address.
    """
    if os.name != "nt":
        return []

    max_adapter_description_length = 128
    max_adapter_name_length = 256
    max_adapter_address_length = 8

    class IP_ADDRESS_STRING(ctypes.Structure):
        _fields_ = [("String", ctypes.c_char * 16)]

    class IP_MASK_STRING(ctypes.Structure):
        _fields_ = [("String", ctypes.c_char * 16)]

    class IP_ADDR_STRING(ctypes.Structure):
        pass

    ip_addr_pointer = ctypes.POINTER(IP_ADDR_STRING)
    IP_ADDR_STRING._fields_ = [
        ("Next", ip_addr_pointer),
        ("IpAddress", IP_ADDRESS_STRING),
        ("IpMask", IP_MASK_STRING),
        ("Context", wintypes.DWORD),
    ]

    class IP_ADAPTER_INFO(ctypes.Structure):
        pass

    adapter_pointer = ctypes.POINTER(IP_ADAPTER_INFO)
    IP_ADAPTER_INFO._fields_ = [
        ("Next", adapter_pointer),
        ("ComboIndex", wintypes.DWORD),
        ("AdapterName", ctypes.c_char * (max_adapter_name_length + 4)),
        ("Description", ctypes.c_char * (max_adapter_description_length + 4)),
        ("AddressLength", wintypes.UINT),
        ("Address", ctypes.c_ubyte * max_adapter_address_length),
        ("Index", wintypes.DWORD),
        ("Type", wintypes.UINT),
        ("DhcpEnabled", wintypes.UINT),
        ("CurrentIpAddress", ip_addr_pointer),
        ("IpAddressList", IP_ADDR_STRING),
        ("GatewayList", IP_ADDR_STRING),
        ("DhcpServer", IP_ADDR_STRING),
        ("HaveWins", wintypes.BOOL),
        ("PrimaryWinsServer", IP_ADDR_STRING),
        ("SecondaryWinsServer", IP_ADDR_STRING),
        ("LeaseObtained", wintypes.ULONG),
        ("LeaseExpires", wintypes.ULONG),
    ]

    size = wintypes.ULONG(0)
    get_adapters = ctypes.windll.iphlpapi.GetAdaptersInfo
    get_adapters(None, ctypes.byref(size))
    if not size.value:
        return []
    buffer = ctypes.create_string_buffer(size.value)
    current = ctypes.cast(buffer, adapter_pointer)
    if get_adapters(current, ctypes.byref(size)) != 0:
        return []

    rows = []
    tunnel_words = ("xray", "wintun", "tunnel", "tap", "tun", "wireguard")
    while current:
        adapter = current.contents
        description = adapter.Description.decode("utf-8", "replace").casefold()
        gateway = adapter.GatewayList.IpAddress.String.decode("ascii", "ignore")
        # 24=loopback, 53=prop virtual, 131=tunnel.  A usable gateway keeps
        # disconnected/host-only virtual adapters out without assuming that
        # every real connection must be Ethernet.
        eligible = (
            adapter.Type not in (24, 53, 131)
            and _valid_ipv4(gateway)
            and not any(word in description for word in tunnel_words)
        )
        if eligible:
            address_row = adapter.IpAddressList
            while True:
                value = address_row.IpAddress.String.decode("ascii", "ignore")
                if _valid_ipv4(value):
                    priority = 0 if adapter.Type in (6, 71) else 1
                    rows.append((priority, int(adapter.Index), value))
                if not address_row.Next:
                    break
                address_row = address_row.Next.contents
        current = adapter.Next
    return [value for _, _, value in sorted(set(rows))]


def physical_ipv4_candidates():
    """List likely physical IPv4 source addresses without changing routes."""
    try:
        values = _windows_physical_ipv4s()
    except (AttributeError, OSError, TypeError, ValueError):
        values = []
    if not values:
        try:
            values = [row[4][0] for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
        except OSError:
            values = []
    return list(dict.fromkeys(value for value in values if _valid_ipv4(value)))


def _tls_source_reachable(source, host, port, timeout):
    raw = socket.create_connection((host, port), timeout=timeout, source_address=(source, 0))
    try:
        with ssl.create_default_context().wrap_socket(raw, server_hostname=host):
            return True
    finally:
        raw.close()


def physical_https_source(host, port=443, timeout=2.5):
    """Select a physical source address after a key-free TLS handshake.

    The probe sends no HTTP request and therefore cannot create model/media
    usage.  Results are cached per host and current adapter-address set.
    """
    candidates = tuple(physical_ipv4_candidates())
    cache_key = (host.casefold(), int(port), candidates)
    cached = _SOURCE_CACHE.get(cache_key, "")
    if cached:
        return cached
    for source in candidates:
        try:
            if _tls_source_reachable(source, host, port, timeout):
                if len(_SOURCE_CACHE) >= 32:
                    _SOURCE_CACHE.clear()
                _SOURCE_CACHE[cache_key] = source
                return source
        except (OSError, ssl.SSLError, TimeoutError):
            continue
    return ""

async def retry_wait(delay, token):
    remaining = delay
    while remaining > 0:
        token.check()
        step = min(0.2, remaining)
        await asyncio.sleep(step)
        remaining -= step
    token.check()

async def read_with_retry(operation, token, progress, label):
    """Initial attempt + at most 3 retries, only for transport failures or 5xx."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        token.check()
        try:
            return await operation()
        except NETWORK_FAILURES:
            if attempt == len(RETRY_DELAYS):
                raise
        except httpx.HTTPStatusError as error:
            if not 500 <= error.response.status_code < 600 or attempt == len(RETRY_DELAYS):
                raise
        delay = RETRY_DELAYS[attempt]
        progress(f'{label}暂时失败，{delay:g} 秒后重试（{attempt + 1}/3，不重新提交生成）')
        await retry_wait(delay, token)
