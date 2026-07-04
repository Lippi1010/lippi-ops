from datetime import datetime, timezone
from pathlib import Path

from lippi_ops.modules.iam import collector


ROOT = Path(__file__).resolve().parents[1]


def _filetime(value: datetime) -> str:
    unix_seconds = int(value.replace(tzinfo=timezone.utc).timestamp())
    return str(unix_seconds * 10_000_000 + 116444736000000000)


def test_iam_sync_requests_exact_last_logon_attribute():
    source = (ROOT / "lippi_ops/modules/iam/collector.py").read_text(encoding="utf-8")

    assert '"lastLogon",' in source


def test_iam_account_uses_newer_exact_last_logon_over_replicated_timestamp():
    timestamp_value = datetime(2026, 6, 26, 2, 39, tzinfo=timezone.utc)
    exact_value = datetime(2026, 7, 3, 1, 5, tzinfo=timezone.utc)

    account = collector._account_from_entry(
        {
            "objectGUID": "guid-1",
            "objectSid": "S-1-5-21-1-500",
            "distinguishedName": "CN=admin,OU=Users,DC=example,DC=com",
            "sAMAccountName": "admin",
            "userAccountControl": 512,
            "lastLogonTimestamp": _filetime(timestamp_value),
            "lastLogon": _filetime(exact_value),
        },
        groups_by_dn={},
        privileged_dns=set(),
        privilege_cache={},
    )

    assert account["last_logon_at"] == exact_value.isoformat(timespec="seconds")
