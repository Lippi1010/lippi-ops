from __future__ import annotations

import ssl


def ensure_legacy_wrap_socket(ssl_module=ssl) -> bool:
    if hasattr(ssl_module, "wrap_socket"):
        return False

    def wrap_socket(
        sock,
        keyfile=None,
        certfile=None,
        server_side=False,
        cert_reqs=None,
        ssl_version=None,
        ca_certs=None,
        do_handshake_on_connect=True,
        suppress_ragged_eofs=True,
        ciphers=None,
    ):
        protocol = ssl_version if ssl_version is not None else ssl_module.PROTOCOL_TLS
        context = ssl_module.SSLContext(protocol)
        if cert_reqs is not None:
            context.verify_mode = cert_reqs
        if ca_certs:
            context.load_verify_locations(ca_certs)
        if certfile:
            context.load_cert_chain(certfile, keyfile)
        if ciphers:
            context.set_ciphers(ciphers)
        return context.wrap_socket(
            sock,
            server_side=server_side,
            do_handshake_on_connect=do_handshake_on_connect,
            suppress_ragged_eofs=suppress_ragged_eofs,
        )

    ssl_module.wrap_socket = wrap_socket
    return True
