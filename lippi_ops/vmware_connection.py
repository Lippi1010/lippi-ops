from __future__ import annotations

import ssl


def build_smart_connect_kwargs(
    host: str,
    username: str,
    password: str,
    verify_ssl: bool = False,
    port: int | None = None,
) -> dict:
    clean_host, parsed_port = split_host_port(host)
    selected_port = int(port or parsed_port or 443)
    return {
        "host": clean_host,
        "user": username,
        "pwd": password,
        "port": selected_port,
        "sslContext": vmware_ssl_context(verify_ssl),
    }


def split_host_port(host: str) -> tuple[str, int | None]:
    value = str(host or "").strip()
    if value.startswith("[") and "]" in value:
        end = value.index("]")
        name = value[1:end]
        rest = value[end + 1 :]
        if rest.startswith(":") and rest[1:].isdigit():
            return name, int(rest[1:])
        return name, None
    if value.count(":") == 1:
        name, maybe_port = value.rsplit(":", 1)
        if maybe_port.isdigit():
            return name, int(maybe_port)
    return value, None


def vmware_ssl_context(verify_ssl: bool) -> ssl.SSLContext:
    if verify_ssl:
        return ssl.create_default_context()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context

