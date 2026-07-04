from __future__ import annotations

from typing import Any, Mapping

from lippi_ops.platform_settings import PASSWORD_MASK

from .collector import collect_directory, test_connection
from .db import (
    create_sync_log,
    finish_sync_log,
    get_config,
    record_connection_test,
    replace_inventory,
)


def test_saved_connection(config_override: Mapping[str, Any] | None = None) -> dict:
    config = get_config(mask_secret=False)
    if config_override:
        override = dict(config_override)
        if not override.get("bind_password") or override.get("bind_password") == PASSWORD_MASK:
            override.pop("bind_password", None)
        config.update(override)
    try:
        result = test_connection(config)
    except Exception as exc:
        record_connection_test("failed", str(exc))
        raise
    record_connection_test("success", "")
    return result


def run_sync(sync_type: str = "manual", triggered_by: str = "system") -> dict:
    log_id = create_sync_log(sync_type, triggered_by)
    try:
        config = get_config(mask_secret=False)
        collected = collect_directory(config)
        result = replace_inventory(collected["accounts"], collected["groups"])
        finish_sync_log(
            log_id,
            "success",
            account_count=result["account_count"],
            group_count=result["group_count"],
            risk_count=result["risk_count"],
        )
        return {"success": True, "log_id": log_id, **result}
    except Exception as exc:
        finish_sync_log(log_id, "failed", error=str(exc))
        raise
