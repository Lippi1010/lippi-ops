from __future__ import annotations

import ipaddress
import os


def resolve_client_ip(client_host: str, forwarded_for: str = "", trusted_proxies: str | None = None) -> str:
    client = str(client_host or "").strip()
    if not client:
        return ""
    trusted = trusted_proxies if trusted_proxies is not None else os.getenv("LIPPI_OPS_TRUSTED_PROXIES", "")
    if not _is_trusted_proxy(client, trusted):
        return client
    forwarded = str(forwarded_for or "").split(",", 1)[0].strip()
    return forwarded or client


def client_ip_from_request(request) -> str:
    client_host = request.client.host if getattr(request, "client", None) else ""
    return resolve_client_ip(client_host, request.headers.get("x-forwarded-for", ""))


def _is_trusted_proxy(client_host: str, trusted_proxies: str) -> bool:
    entries = [item.strip() for item in str(trusted_proxies or "").split(",") if item.strip()]
    if not entries:
        return False
    if "*" in entries:
        return True
    try:
        client_ip = ipaddress.ip_address(client_host)
    except ValueError:
        return client_host in entries
    for entry in entries:
        try:
            if "/" in entry:
                if client_ip in ipaddress.ip_network(entry, strict=False):
                    return True
            elif client_ip == ipaddress.ip_address(entry):
                return True
        except ValueError:
            if client_host == entry:
                return True
    return False

