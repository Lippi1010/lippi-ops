from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any, Mapping


USER_ACCOUNT_CONTROL = {
    "ACCOUNTDISABLE": 0x0002,
    "LOCKOUT": 0x0010,
    "DONT_EXPIRE_PASSWORD": 0x10000,
    "PASSWORD_EXPIRED": 0x800000,
}
PRIVILEGED_GROUP_NAMES = {
    "domain admins",
    "enterprise admins",
    "schema admins",
    "administrators",
}
PRIVILEGED_SID_SUFFIXES = ("-512", "-518", "-519")
PRIMARY_GROUP_PRIVILEGED_RIDS = {
    "512": "Domain Admins",
    "518": "Schema Admins",
    "519": "Enterprise Admins",
    "544": "Administrators",
}
BUILTIN_ADMINISTRATORS_SID = "S-1-5-32-544"
BUILTIN_ADMIN_RID = "-500"


def test_connection(config: Mapping[str, Any]) -> dict:
    ldap3 = _ldap3()
    _validate_config(config)
    server = ldap3.Server(
        str(config.get("domain_host") or ""),
        port=int(config.get("port") or 636),
        use_ssl=bool(config.get("use_ssl")),
        connect_timeout=int(config.get("timeout_seconds") or 8),
        get_info=ldap3.NONE,
    )
    conn = ldap3.Connection(
        server,
        user=str(config.get("bind_dn") or ""),
        password=str(config.get("bind_password") or ""),
        auto_bind=True,
        receive_timeout=int(config.get("timeout_seconds") or 8),
    )
    try:
        return {"success": True, "server": str(config.get("domain_host") or ""), "message": "LDAP connection ok"}
    finally:
        conn.unbind()


def collect_directory(config: Mapping[str, Any]) -> dict:
    ldap3 = _ldap3()
    _validate_config(config)
    server = ldap3.Server(
        str(config["domain_host"]),
        port=int(config.get("port") or 636),
        use_ssl=bool(config.get("use_ssl")),
        connect_timeout=int(config.get("timeout_seconds") or 8),
        get_info=ldap3.NONE,
    )
    conn = ldap3.Connection(
        server,
        user=str(config.get("bind_dn") or ""),
        password=str(config.get("bind_password") or ""),
        auto_bind=True,
        receive_timeout=int(config.get("timeout_seconds") or 8),
    )
    try:
        base_dn = str(config["base_dn"])
        group_entries = _paged_search(
            conn,
            base_dn,
            "(&(objectClass=group))",
            [
                "objectGUID",
                "objectSid",
                "distinguishedName",
                "cn",
                "name",
                "sAMAccountName",
                "description",
                "groupType",
                "member",
                "memberOf",
            ],
            ldap3,
        )
        groups = [_group_from_entry(entry) for entry in group_entries]
        groups_by_dn = {group["dn"].lower(): group for group in groups if group.get("dn")}
        privileged_dns = _privileged_group_dns(groups)
        privilege_cache: dict[str, list[str]] = {}
        for group in groups:
            via = _group_privilege_chain(group.get("dn", ""), groups_by_dn, privileged_dns, privilege_cache)
            group["is_privileged_group"] = bool(via)
            if group["is_privileged_group"]:
                group["privileged_via"] = via

        user_entries = _paged_search(
            conn,
            base_dn,
            "(&(objectCategory=person)(objectClass=user))",
            [
                "objectGUID",
                "objectSid",
                "distinguishedName",
                "sAMAccountName",
                "userPrincipalName",
                "cn",
                "name",
                "displayName",
                "description",
                "mail",
                "mobile",
                "telephoneNumber",
                "department",
                "title",
                "company",
                "memberOf",
                "primaryGroupID",
                "userAccountControl",
                "lockoutTime",
                "accountExpires",
                "lastLogon",
                "lastLogonTimestamp",
                "pwdLastSet",
                "msDS-UserPasswordExpiryTimeComputed",
            ],
            ldap3,
        )
        accounts = [
            _account_from_entry(entry, groups_by_dn, privileged_dns, privilege_cache)
            for entry in user_entries
        ]
        return {"accounts": accounts, "groups": groups}
    finally:
        conn.unbind()


def _paged_search(conn, base_dn: str, search_filter: str, attributes: list[str], ldap3) -> list[dict]:
    rows: list[dict] = []
    for entry in conn.extend.standard.paged_search(
        search_base=base_dn,
        search_filter=search_filter,
        search_scope=ldap3.SUBTREE,
        attributes=attributes,
        paged_size=500,
        generator=True,
    ):
        if entry.get("type") != "searchResEntry":
            continue
        attrs = entry.get("attributes") or {}
        attrs["distinguishedName"] = entry.get("dn") or attrs.get("distinguishedName") or ""
        rows.append(attrs)
    return rows


def _group_from_entry(entry: Mapping[str, Any]) -> dict:
    members = _list_value(entry.get("member"))
    member_of = _list_value(entry.get("memberOf"))
    group_type_raw = _int(entry.get("groupType"))
    return {
        "object_guid": _guid_value(entry.get("objectGUID")),
        "sid": _sid_value(entry.get("objectSid")),
        "dn": _clean(entry.get("distinguishedName")),
        "name": _clean(entry.get("name")) or _clean(entry.get("cn")),
        "sam_account_name": _clean(entry.get("sAMAccountName")),
        "description": _clean(entry.get("description")),
        "group_type": str(group_type_raw) if group_type_raw else "",
        "scope": _group_scope(group_type_raw),
        "ou_path": ou_path(_clean(entry.get("distinguishedName"))),
        "member_count": len(members),
        "members": members,
        "member_of": member_of,
        "is_privileged_group": False,
        "raw": _safe_raw(entry),
    }


def _account_from_entry(entry: Mapping[str, Any], groups_by_dn: Mapping[str, Mapping[str, Any]], privileged_dns: set[str], privilege_cache: dict[str, list[str]]) -> dict:
    dn = _clean(entry.get("distinguishedName"))
    sid = _sid_value(entry.get("objectSid"))
    sam = _clean(entry.get("sAMAccountName"))
    uac = _int(entry.get("userAccountControl"))
    member_of = _list_value(entry.get("memberOf"))
    cn = _clean(entry.get("cn"))
    display_name = _clean(entry.get("displayName")) or cn or _clean(entry.get("name")) or sam
    primary_group_id = _clean(entry.get("primaryGroupID"))
    privileged_via = _account_privilege_via(sam, sid, primary_group_id, member_of, groups_by_dn, privileged_dns, privilege_cache)
    return {
        "object_guid": _guid_value(entry.get("objectGUID")),
        "sid": sid,
        "dn": dn,
        "sam_account_name": sam,
        "user_principal_name": _clean(entry.get("userPrincipalName")),
        "display_name": display_name,
        "cn": cn,
        "description": _clean(entry.get("description")),
        "mail": _clean(entry.get("mail")),
        "mobile": _clean(entry.get("mobile")) or _clean(entry.get("telephoneNumber")),
        "department": _clean(entry.get("department")),
        "title": _clean(entry.get("title")),
        "company": _clean(entry.get("company")),
        "ou_path": ou_path(dn),
        "enabled": not bool(uac & USER_ACCOUNT_CONTROL["ACCOUNTDISABLE"]),
        "locked": bool(_int(entry.get("lockoutTime")) or (uac & USER_ACCOUNT_CONTROL["LOCKOUT"])),
        "account_expires_at": filetime_to_iso(entry.get("accountExpires"), account_expires=True),
        "last_logon_at": latest_filetime_to_iso(entry.get("lastLogon"), entry.get("lastLogonTimestamp")),
        "pwd_last_set_at": filetime_to_iso(entry.get("pwdLastSet")),
        "password_never_expires": bool(uac & USER_ACCOUNT_CONTROL["DONT_EXPIRE_PASSWORD"]),
        "password_expired": bool(uac & USER_ACCOUNT_CONTROL["PASSWORD_EXPIRED"]),
        "password_expires_at": filetime_to_iso(entry.get("msDS-UserPasswordExpiryTimeComputed"), account_expires=True),
        "member_of": member_of,
        "primary_group_id": primary_group_id,
        "user_account_control": uac,
        "is_privileged": bool(privileged_via),
        "privileged_via": privileged_via,
        "raw": _safe_raw(entry),
    }


def _privileged_group_dns(groups: list[dict]) -> set[str]:
    dns: set[str] = set()
    for group in groups:
        sid = str(group.get("sid") or "")
        name = str(group.get("name") or "").strip().lower()
        sam = str(group.get("sam_account_name") or "").strip().lower()
        if sid == BUILTIN_ADMINISTRATORS_SID or sid.endswith(PRIVILEGED_SID_SUFFIXES) or name in PRIVILEGED_GROUP_NAMES or sam in PRIVILEGED_GROUP_NAMES:
            dns.add(str(group.get("dn") or "").lower())
    return {dn for dn in dns if dn}


def _account_privilege_via(sam: str, sid: str, primary_group_id: str, member_of: list[str], groups_by_dn: Mapping[str, Mapping[str, Any]], privileged_dns: set[str], privilege_cache: dict[str, list[str]]) -> list[str]:
    via: list[str] = []
    if sid.endswith(BUILTIN_ADMIN_RID) or sam.lower() == "administrator":
        via.append("administrator")
    primary_label = PRIMARY_GROUP_PRIVILEGED_RIDS.get(str(primary_group_id or "").strip())
    if primary_label:
        via.append(f"{primary_label} (primary group)")
    for dn in member_of:
        via.extend(_group_privilege_chain(dn, groups_by_dn, privileged_dns, privilege_cache))
    return _dedupe(via)


def _group_privilege_chain(dn: str, groups_by_dn: Mapping[str, Mapping[str, Any]], privileged_dns: set[str], privilege_cache: dict[str, list[str]], seen: set[str] | None = None) -> list[str]:
    key = str(dn or "").lower()
    if not key:
        return []
    if key in privilege_cache:
        return privilege_cache[key]
    seen = seen or set()
    if key in seen:
        return []
    seen.add(key)
    group = groups_by_dn.get(key)
    if not group:
        privilege_cache[key] = _privileged_group_label_from_dn(dn)
        return privilege_cache[key]
    via: list[str] = []
    if key in privileged_dns:
        via.append(str(group.get("name") or group.get("sam_account_name") or group.get("dn") or "privileged group"))
    for parent_dn in group.get("member_of") or []:
        via.extend(_group_privilege_chain(parent_dn, groups_by_dn, privileged_dns, privilege_cache, seen))
    privilege_cache[key] = _dedupe(via)
    return privilege_cache[key]


def _privileged_group_label_from_dn(dn: str) -> list[str]:
    common_name = _dn_common_name(dn)
    if common_name.lower() in PRIVILEGED_GROUP_NAMES:
        return [common_name]
    return []


def _dn_common_name(dn: str) -> str:
    first = str(dn or "").split(",", 1)[0].strip()
    if first.upper().startswith("CN="):
        return first[3:].replace(r"\,", ",").strip()
    return ""


def _group_scope(group_type: int) -> str:
    if group_type & 0x00000008:
        return "universal"
    if group_type & 0x00000004:
        return "domain_local"
    if group_type & 0x00000002:
        return "global"
    return ""


def filetime_to_iso(value: Any, account_expires: bool = False) -> str:
    value = _first_value(value)
    if isinstance(value, datetime):
        dt = value
    else:
        text = _clean(value)
        if not text:
            return ""
        try:
            number = int(text)
        except (TypeError, ValueError):
            return text
        if number <= 0:
            return ""
        if account_expires and number >= 9223372036854775807:
            return ""
        try:
            dt = datetime.fromtimestamp((number - 116444736000000000) / 10_000_000, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def latest_filetime_to_iso(*values: Any) -> str:
    fallback = ""
    candidates: list[tuple[datetime, str]] = []
    for value in values:
        iso_value = filetime_to_iso(value)
        if not iso_value:
            continue
        if not fallback:
            fallback = iso_value
        try:
            parsed = datetime.fromisoformat(iso_value.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        candidates.append((parsed.astimezone(timezone.utc), iso_value))
    if candidates:
        return max(candidates, key=lambda item: item[0])[1]
    return fallback


def ou_path(dn: str) -> str:
    parts = []
    for part in str(dn or "").split(","):
        part = part.strip()
        if part.upper().startswith("OU="):
            parts.append(part[3:])
    return "/".join(reversed(parts))


def _guid_value(value: Any) -> str:
    value = _first_value(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes):
        try:
            return str(uuid.UUID(bytes_le=value))
        except (ValueError, AttributeError):
            return value.hex()
    text = _clean(value)
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]
    return text


def _sid_value(value: Any) -> str:
    value = _first_value(value)
    if isinstance(value, bytes):
        return _sid_bytes(value)
    return _clean(value)


def _sid_bytes(data: bytes) -> str:
    if len(data) < 8:
        return data.hex()
    revision = data[0]
    sub_authority_count = data[1]
    identifier_authority = int.from_bytes(data[2:8], "big")
    parts = [f"S-{revision}-{identifier_authority}"]
    offset = 8
    for _ in range(sub_authority_count):
        if offset + 4 > len(data):
            break
        parts.append(str(int.from_bytes(data[offset : offset + 4], "little")))
        offset += 4
    return "-".join(parts)


def _safe_raw(entry: Mapping[str, Any]) -> dict:
    raw = {}
    for key, value in entry.items():
        if key in {"objectGUID", "objectSid"}:
            raw[key] = _guid_value(value) if key == "objectGUID" else _sid_value(value)
        elif isinstance(value, str):
            raw[key] = _clean(value)
        elif isinstance(value, (int, float, bool)) or value is None:
            raw[key] = value
        elif isinstance(value, list):
            raw[key] = [_clean(item) for item in value]
        else:
            raw[key] = _clean(value)
    return raw


def _list_value(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        return [_clean(item) for item in value if _clean(item)]
    return [_clean(value)] if _clean(value) else []


def _int(value: Any) -> int:
    value = _first_value(value)
    try:
        return int(_clean(value) or "0")
    except (TypeError, ValueError):
        return 0


def _clean(value: Any) -> str:
    value = _first_value(value)
    if value is None:
        return ""
    if isinstance(value, bytes):
        return _strip_unsafe_chars(_decode_bytes(value))
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    return _strip_unsafe_chars(str(value))


def _strip_unsafe_chars(value: str) -> str:
    return "".join(ch for ch in value.replace("\x00", "") if ch >= " " or ch in "\t\n\r").strip()


def _first_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, set)):
        for item in value:
            if item not in (None, ""):
                return item
        return ""
    return value


def _decode_bytes(value: bytes) -> str:
    for encoding in ("utf-8", "utf-16-le", "gb18030"):
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            continue
    return value.hex()


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        key = value.lower()
        if not value or key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def _legacy_validate_config(config: Mapping[str, Any]) -> None:
    if not _clean(config.get("domain_host")):
        raise ValueError("域控地址不能为空")
    if not _clean(config.get("bind_dn")):
        raise ValueError("绑定账号不能为空")
    if not _clean(config.get("bind_password")):
        raise ValueError("绑定账号密码不能为空")
    if not _clean(config.get("base_dn")):
        raise ValueError("Base DN 不能为空")


def _legacy_ldap3():
    try:
        import ldap3
    except Exception as exc:
        raise RuntimeError("缺少 LDAP 依赖 ldap3，请在运行环境安装 python3-ldap3 或 ldap3") from exc
    return ldap3


def _validate_config(config: Mapping[str, Any]) -> None:
    if not _clean(config.get("domain_host")):
        raise ValueError("域控地址不能为空")
    if not _clean(config.get("bind_dn")):
        raise ValueError("绑定账号不能为空")
    if not _clean(config.get("bind_password")):
        raise ValueError("绑定账号密码不能为空")
    if not _clean(config.get("base_dn")):
        raise ValueError("Base DN 不能为空")


def _ldap3():
    try:
        import ldap3
    except Exception as exc:
        raise RuntimeError("缺少 LDAP 依赖 ldap3，请在运行环境中安装 python3-ldap3 或 ldap3") from exc
    return ldap3
