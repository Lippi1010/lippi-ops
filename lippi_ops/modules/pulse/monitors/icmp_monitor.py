"""ICMP connectivity checks."""

from __future__ import annotations

import logging
import platform
import re
import subprocess
import ipaddress

logger = logging.getLogger('lippipulse.icmp')
HOSTNAME_PATTERN = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]$")


def ping_host(ip: str, count=3, timeout=4) -> dict:
    try:
        target = validate_ping_target(ip)
    except ValueError as exc:
        return {
            'alive': False,
            'latency': 0,
            'loss': 100,
            'detail': str(exc),
        }
    system = platform.system().lower()
    try:
        if system == 'windows':
            cmd = ['ping', '-n', str(count), '-w', str(timeout * 1000), target]
        else:
            cmd = ['ping', '-c', str(count), '-W', str(timeout), target]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max(timeout * count + 5, 5),
        )
        output = (result.stdout or '') + (result.stderr or '')
        loss = 100.0
        latency = 0.0

        if system == 'windows':
            loss_match = re.search(r'(\d+)% loss', output, re.IGNORECASE)
            latency_match = re.search(r'Average = (\d+)ms', output, re.IGNORECASE)
        else:
            loss_match = re.search(r'(\d+(?:\.\d+)?)% packet loss', output, re.IGNORECASE)
            latency_match = re.search(r'(?:rtt|round-trip).*?= [\d.]+/([\d.]+)/', output, re.IGNORECASE)

        if loss_match:
            loss = float(loss_match.group(1))
        if latency_match:
            latency = float(latency_match.group(1))

        return {
            'alive': loss < 100,
            'latency': round(latency, 2),
            'loss': round(loss, 2),
            'detail': output.strip(),
        }
    except subprocess.TimeoutExpired:
        logger.warning('Ping timeout: %s', ip)
        return {
            'alive': False,
            'latency': 0,
            'loss': 100,
            'detail': f'Ping timeout ({timeout * count}s)',
        }
    except Exception as exc:
        logger.error('Ping failed for %s: %s', ip, exc)
        return {
            'alive': False,
            'latency': 0,
            'loss': 100,
            'detail': f'Ping error: {exc}',
        }


def validate_ping_target(value: str) -> str:
    target = str(value or "").strip()
    if not target or target.startswith("-"):
        raise ValueError("Invalid ping target")
    try:
        ipaddress.ip_address(target)
        return target
    except ValueError:
        pass
    if not HOSTNAME_PATTERN.match(target) or ".." in target:
        raise ValueError("Invalid ping target")
    return target
