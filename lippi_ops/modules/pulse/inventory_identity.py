"""Helpers for normalizing hardware model and service tag values."""

from __future__ import annotations

import re

EMPTY_VALUES = {'', '-', 'none', 'null', 'unknown', 'n/a', 'na'}

OS_MARKERS = (
    'esxi',
    'vmware',
    'kernel',
    'linux',
    'windows server',
    'build-',
    'build ',
    'update ',
    ' patch ',
)

HARDWARE_MODEL_MARKERS = (
    'poweredge',
    'vxrail',
    'powervault',
    'powerstore',
    'dell emc',
    'dell storage',
    'precision rack',
)

SOFTWARE_VERSION_RE = re.compile(
    r'^\d+(?:\.\d+)+(?:[\s._-]*(?:\d+|u\d+|p\d+|a\d+|build[-\s]?\d+))*$',
    re.IGNORECASE,
)


def clean_inventory_text(value) -> str:
    if value is None:
        return ''
    text = str(value).strip()
    if not text:
        return ''
    lower = text.lower()
    if lower in EMPTY_VALUES or 'no such' in lower or 'endofmib' in lower or 'end of mib' in lower:
        return ''
    return text


def looks_like_os_version(value) -> bool:
    text = clean_inventory_text(value)
    if not text:
        return False
    lower = f' {text.lower()} '
    if any(marker in lower for marker in OS_MARKERS):
        return True
    return bool(SOFTWARE_VERSION_RE.match(text))


def looks_like_hardware_model(value) -> bool:
    text = clean_inventory_text(value)
    if not text:
        return False
    lower = text.lower()
    if any(marker in lower for marker in HARDWARE_MODEL_MARKERS):
        return True
    return bool(re.search(r'\b[crmtxe]\d{3,4}\b', lower) and any(char.isspace() for char in text))


def clean_inventory_model(value) -> str:
    text = clean_inventory_text(value)
    if not text or looks_like_os_version(text):
        return ''
    return text[:64]


def clean_inventory_service_tag(value) -> str:
    text = clean_inventory_text(value)
    if not text:
        return ''
    if looks_like_os_version(text) or looks_like_hardware_model(text):
        return ''
    if any(char.isspace() for char in text) or len(text) > 32:
        return ''
    return text.upper()


def sanitize_inventory_identity(model=None, service_tag=None) -> tuple[str, str]:
    clean_model = clean_inventory_model(model)
    clean_tag = clean_inventory_service_tag(service_tag)
    if not clean_model and looks_like_hardware_model(service_tag):
        clean_model = clean_inventory_model(service_tag)
    return clean_model, clean_tag
