from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from . import __version__


BACKUP_FORMAT = 1
DEFAULT_BACKUP_DIR = Path("/var/backups/lippi-ops") if os.name != "nt" else Path.cwd() / "backups"


@dataclass(frozen=True)
class DatabaseTarget:
    name: str
    path: Path | None
    archive_name: str
    uri: str = ""
    engine: str = "sqlite"


@dataclass(frozen=True)
class BackupResult:
    archive: Path
    included_databases: tuple[str, ...]
    skipped_databases: tuple[str, ...]


@dataclass(frozen=True)
class RestoreResult:
    archive: Path
    restored_databases: tuple[str, ...]
    restored_config: bool


def create_backup(
    env_file: str | Path | None = None,
    backup_dir: str | Path | None = None,
    reason: str = "manual",
    include_config: bool = True,
    retention_days: int | None = None,
) -> BackupResult:
    env_path = Path(env_file) if env_file else None
    env = load_env(env_path)
    backup_root = Path(backup_dir or env.get("LIPPI_OPS_BACKUP_DIR") or DEFAULT_BACKUP_DIR)
    backup_root.mkdir(parents=True, exist_ok=True)
    _chmod_private(backup_root)

    targets = database_targets(env)
    included: list[str] = []
    skipped: list[str] = []
    manifest = {
        "format": BACKUP_FORMAT,
        "app": "Lippi Ops",
        "version": __version__,
        "reason": _safe_reason(reason),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "databases": [],
        "config": {"included": False, "archive": ""},
    }

    with tempfile.TemporaryDirectory(prefix="lippi-ops-backup-") as tmp_name:
        staging = Path(tmp_name)
        db_dir = staging / "databases"
        db_dir.mkdir()

        for target in targets:
            exists = target.path.exists() if target.path is not None else bool(target.uri)
            record = {
                "name": target.name,
                "source": str(target.path) if target.path is not None else target.uri,
                "archive": target.archive_name,
                "engine": target.engine,
                "exists": exists,
                "bytes": 0,
                "sha256": "",
            }
            if exists:
                destination = staging / target.archive_name
                destination.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if target.engine == "postgres":
                        _dump_postgres_database(target.uri, destination)
                    elif target.path is not None:
                        _copy_sqlite_database(target.path, destination)
                except Exception as exc:
                    raise RuntimeError(f"{target.name} database backup failed: {describe_process_error(exc)}") from exc
                record["bytes"] = destination.stat().st_size
                record["sha256"] = sha256_file(destination)
                included.append(target.name)
            else:
                skipped.append(target.name)
            manifest["databases"].append(record)

        if include_config and env_path and env_path.exists():
            config_destination = staging / "config" / "lippi-ops.env"
            config_destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(env_path, config_destination)
                manifest["config"] = {
                    "included": True,
                    "archive": "config/lippi-ops.env",
                    "source": str(env_path),
                    "sha256": sha256_file(config_destination),
                }
            except OSError as exc:
                manifest["config"] = {
                    "included": False,
                    "archive": "",
                    "source": str(env_path),
                    "error": describe_process_error(exc),
                }

        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        archive = _next_archive_path(backup_root, manifest["reason"])
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(staging / "manifest.json", arcname="manifest.json")
            for record in manifest["databases"]:
                if record["exists"]:
                    tar.add(staging / record["archive"], arcname=record["archive"])
            if manifest["config"]["included"]:
                tar.add(staging / manifest["config"]["archive"], arcname=manifest["config"]["archive"])

    if retention_days and retention_days > 0:
        prune_backups(backup_root, retention_days)
    return BackupResult(archive=archive, included_databases=tuple(included), skipped_databases=tuple(skipped))


def restore_backup(
    archive: str | Path,
    env_file: str | Path | None = None,
    restore_config: bool = True,
) -> RestoreResult:
    archive_path = Path(archive)
    env_path = Path(env_file) if env_file else None
    if not archive_path.exists():
        raise FileNotFoundError(f"backup archive not found: {archive_path}")

    with tarfile.open(archive_path, "r:gz") as tar:
        manifest = _read_manifest(tar)
        archive_env = _read_archive_env(tar, manifest) if restore_config else {}
        env = load_env(env_path)
        if archive_env:
            env.update(archive_env)
        targets = {target.name: target for target in database_targets(env)}
        restored: list[str] = []
        restore_stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

        if restore_config and env_path and manifest.get("config", {}).get("included"):
            config_record = manifest["config"]
            config_member = str(config_record["archive"])
            config_data = _read_member_bytes(tar, config_member)
            expected = str(config_record.get("sha256", ""))
            if expected and hashlib.sha256(config_data).hexdigest() != expected:
                raise ValueError("config checksum mismatch")
            _backup_existing_file(env_path, restore_stamp)
            env_path.parent.mkdir(parents=True, exist_ok=True)
            env_path.write_bytes(config_data)

        for record in manifest.get("databases", []):
            if not record.get("exists"):
                continue
            name = str(record["name"])
            target = targets.get(name)
            if not target:
                continue
            data = _read_member_bytes(tar, str(record["archive"]))
            expected = str(record.get("sha256", ""))
            if expected and hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"{name} database checksum mismatch")
            if target.engine == "postgres":
                with tempfile.NamedTemporaryFile(delete=False, suffix=".dump") as tmp:
                    tmp.write(data)
                    tmp_path = Path(tmp.name)
                try:
                    _restore_postgres_database(target.uri, tmp_path)
                finally:
                    tmp_path.unlink(missing_ok=True)
                restored.append(name)
                continue
            if target.path is None:
                continue
            target.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(delete=False, dir=target.path.parent) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            _backup_existing_file(target.path, restore_stamp)
            os.replace(tmp_path, target.path)
            restored.append(name)

    return RestoreResult(
        archive=archive_path,
        restored_databases=tuple(restored),
        restored_config=bool(restore_config and env_path and manifest.get("config", {}).get("included")),
    )


def list_backups(backup_dir: str | Path | None = None) -> list[Path]:
    root = Path(backup_dir or DEFAULT_BACKUP_DIR)
    if not root.exists():
        return []
    archives = {path.resolve(): path for pattern in ("*.tar.gz", "*.tgz") for path in root.glob(pattern)}
    return sorted(archives.values(), key=lambda item: item.stat().st_mtime, reverse=True)


def inspect_backup(archive: str | Path) -> dict:
    archive_path = Path(archive)
    with tarfile.open(archive_path, "r:gz") as tar:
        manifest = _read_manifest(tar)
        integrity = _verify_manifest_members(tar, manifest)
    return {
        "filename": archive_path.name,
        "path": str(archive_path),
        "size": archive_path.stat().st_size if archive_path.exists() else 0,
        "modified_at": archive_path.stat().st_mtime if archive_path.exists() else 0,
        "manifest": manifest,
        "integrity": integrity,
    }


def integrity_check(archive: str | Path) -> dict:
    return inspect_backup(archive)["integrity"]


def backup_catalog(backup_dir: str | Path | None = None) -> list[dict]:
    catalog: list[dict] = []
    for path in list_backups(backup_dir):
        stat = path.stat()
        item = {
            "filename": path.name,
            "size": stat.st_size,
            "modified_at": stat.st_mtime,
            "created_at": "",
            "version": "",
            "reason": "",
            "included_databases": [],
            "integrity": "unknown",
            "download_url": f"/api/core/backups/download/{path.name}",
        }
        try:
            inspected = inspect_backup(path)
            manifest = inspected["manifest"]
            integrity = inspected["integrity"]
            item.update(
                {
                    "created_at": str(manifest.get("created_at", "")),
                    "version": str(manifest.get("version", "")),
                    "reason": str(manifest.get("reason", "")),
                    "included_databases": [
                        str(record.get("name", ""))
                        for record in manifest.get("databases", [])
                        if record.get("exists")
                    ],
                    "integrity": "ok" if integrity.get("ok") else "failed",
                    "errors": integrity.get("errors", []),
                }
            )
        except Exception as exc:
            item.update({"integrity": "failed", "errors": [str(exc)]})
        catalog.append(item)
    return catalog


def delete_backup(filename: str, backup_dir: str | Path | None = None) -> Path:
    path = _resolve_backup_path(filename, backup_dir)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(filename)
    path.unlink()
    return path


def prune_backups(backup_dir: str | Path, retention_days: int) -> list[Path]:
    root = Path(backup_dir)
    if not root.exists():
        return []
    cutoff = datetime.now(timezone.utc).timestamp() - retention_days * 86400
    removed: list[Path] = []
    for archive in root.glob("lippi-ops-backup-*.tar.gz"):
        if archive.stat().st_mtime < cutoff:
            archive.unlink()
            removed.append(archive)
    return removed


def database_targets(env: dict[str, str]) -> tuple[DatabaseTarget, ...]:
    core_dir = Path(env.get("LIPPI_OPS_DATA_DIR", Path.cwd() / "data"))
    core_uri = env.get("LIPPI_OPS_DB") or f"sqlite:///{core_dir / 'lippi_ops.db'}"
    pulse_data_dir = Path(env.get("LIPPI_OPS_PULSE_DATA_DIR") or env.get("LIPPIPULSE_DATA_DIR", Path.cwd() / "data" / "pulse"))
    pulse_uri = env.get("LIPPI_OPS_PULSE_DB") or env.get("LIPPIPULSE_DB") or f"sqlite:///{pulse_data_dir / 'lippipulse.db'}"
    vcheck_data_dir = Path(env.get("LIPPI_OPS_VCHECK_DATA_DIR") or Path.cwd() / "data" / "vcheck")
    vcheck_uri = env.get("LIPPI_OPS_VCHECK_DB") or env.get("LIPPI_VCHECK_DB") or f"sqlite:///{vcheck_data_dir / 'lippi-vcheck.db'}"
    cmdb_data_dir = Path(env.get("LIPPI_OPS_CMDB_DATA_DIR") or core_dir.parent / "cmdb")
    cmdb_uri = env.get("LIPPI_OPS_CMDB_DB") or f"sqlite:///{cmdb_data_dir / 'lippi-cmdb.db'}"
    iam_data_dir = Path(env.get("LIPPI_OPS_IAM_DATA_DIR") or core_dir.parent / "iam")
    iam_uri = env.get("LIPPI_OPS_IAM_DB") or f"sqlite:///{iam_data_dir / 'lippi-iam.db'}"
    targets = []
    for name, uri in (("core", core_uri), ("pulse", pulse_uri), ("vcheck", vcheck_uri), ("cmdb", cmdb_uri), ("iam", iam_uri)):
        if is_postgres_uri(uri):
            targets.append(DatabaseTarget(name, None, f"databases/{name}.pgdump", uri=normalize_postgres_uri(uri), engine="postgres"))
            continue
        path = sqlite_path_from_uri(uri)
        if path is not None:
            targets.append(DatabaseTarget(name, path, f"databases/{name}.sqlite"))
    return tuple(targets)


def is_postgres_uri(value: str) -> bool:
    return value.startswith("postgres://") or value.startswith("postgresql://") or value.startswith("postgresql+")


def normalize_postgres_uri(value: str) -> str:
    if value.startswith("postgresql+psycopg2://"):
        value = "postgresql://" + value[len("postgresql+psycopg2://") :]
    elif value.startswith("postgresql+psycopg://"):
        value = "postgresql://" + value[len("postgresql+psycopg://") :]
    elif value.startswith("postgres://"):
        value = "postgresql://" + value[len("postgres://") :]
    if not value.startswith("postgresql://"):
        return value
    try:
        parsed = urlsplit(value)
    except ValueError:
        return value
    username = _unquote_url_component(parsed.username or "")
    password = _unquote_url_component(parsed.password or "")
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port else ""
    auth = ""
    if username:
        auth = quote(username, safe="")
        if password:
            auth += f":{quote(password, safe='')}"
        auth += "@"
    netloc = f"{auth}{host}{port}"
    return urlunsplit(("postgresql", netloc, parsed.path, parsed.query, parsed.fragment))


def _unquote_url_component(value: str) -> str:
    decoded = unquote(value)
    if "%25" not in value:
        return decoded
    for _ in range(2):
        next_value = unquote(decoded)
        if next_value == decoded:
            break
        decoded = next_value
    return decoded


def sqlite_path_from_uri(value: str) -> Path | None:
    if not value:
        return None
    if is_postgres_uri(value):
        return None
    if value == "sqlite:///:memory:" or value == "sqlite://":
        return None
    prefix = "sqlite:///"
    if value.startswith(prefix):
        raw = value[len(prefix) :]
        if raw == ":memory:":
            return None
        return Path(raw)
    if value.startswith("sqlite://"):
        raise ValueError(f"unsupported sqlite URL: {value}")
    return Path(value)


def load_env(env_file: Path | None) -> dict[str, str]:
    env = dict(os.environ)
    if not env_file or not env_file.exists():
        return env
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return env
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            env[key] = value
    return env


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_sqlite_database(source: Path, destination: Path) -> None:
    if destination.exists():
        destination.unlink()
    src = None
    dst = None
    try:
        src = sqlite3.connect(str(source))
        dst = sqlite3.connect(str(destination))
        src.backup(dst)
    except sqlite3.DatabaseError:
        shutil.copy2(source, destination)
    finally:
        if dst is not None:
            dst.close()
        if src is not None:
            src.close()


def _dump_postgres_database(uri: str, destination: Path) -> None:
    if destination.exists():
        destination.unlink()
    subprocess.run(
        ["pg_dump", "--format=custom", "--no-owner", "--file", str(destination), normalize_postgres_uri(uri)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _restore_postgres_database(uri: str, source: Path) -> None:
    subprocess.run(
        ["pg_restore", "--clean", "--if-exists", "--no-owner", "--dbname", normalize_postgres_uri(uri), str(source)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def describe_process_error(exc: Exception) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        detail = (exc.stderr or exc.stdout or "").strip()
        if detail:
            return _redact_secret(detail)
        return f"command exited with status {exc.returncode}"
    if isinstance(exc, FileNotFoundError):
        return f"{exc.filename or 'required command'} not found"
    return _redact_secret(str(exc))


def _redact_secret(value: str) -> str:
    return re.sub(r"(postgres(?:ql)?://[^:\s/@]+:)[^@\s]+@", r"\1***@", value)


def _next_archive_path(backup_dir: Path, reason: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = backup_dir / f"lippi-ops-backup-{stamp}-{reason}.tar.gz"
    if not base.exists():
        return base
    for index in range(1, 1000):
        candidate = backup_dir / f"lippi-ops-backup-{stamp}-{reason}-{index}.tar.gz"
        if not candidate.exists():
            return candidate
    raise FileExistsError("could not allocate backup archive name")


def _safe_reason(reason: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", reason.strip().lower()).strip("-")
    return cleaned or "manual"


def _chmod_private(path: Path) -> None:
    if os.name != "nt":
        path.chmod(0o700)


def _read_manifest(tar: tarfile.TarFile) -> dict:
    return json.loads(_read_member_bytes(tar, "manifest.json").decode("utf-8"))


def _read_archive_env(tar: tarfile.TarFile, manifest: dict) -> dict[str, str]:
    config = manifest.get("config", {})
    if not config.get("included"):
        return {}
    data = _read_member_bytes(tar, str(config["archive"])).decode("utf-8")
    parsed: dict[str, str] = {}
    for raw_line in data.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        parsed[key.strip()] = value.strip().strip('"').strip("'")
    return parsed


def _read_member_bytes(tar: tarfile.TarFile, name: str) -> bytes:
    member = tar.getmember(name)
    extracted = tar.extractfile(member)
    if extracted is None:
        raise ValueError(f"archive member is not a file: {name}")
    return extracted.read()


def _verify_manifest_members(tar: tarfile.TarFile, manifest: dict) -> dict:
    errors: list[str] = []
    checked: list[str] = []
    for record in manifest.get("databases", []):
        if not record.get("exists"):
            continue
        name = str(record.get("name", "database"))
        archive_name = str(record.get("archive", ""))
        expected = str(record.get("sha256", ""))
        try:
            data = _read_member_bytes(tar, archive_name)
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            continue
        if expected and hashlib.sha256(data).hexdigest() != expected:
            errors.append(f"{name}: checksum mismatch")
        checked.append(name)

    config = manifest.get("config", {})
    if config.get("included"):
        archive_name = str(config.get("archive", ""))
        expected = str(config.get("sha256", ""))
        try:
            data = _read_member_bytes(tar, archive_name)
        except Exception as exc:
            errors.append(f"config: {exc}")
        else:
            if expected and hashlib.sha256(data).hexdigest() != expected:
                errors.append("config: checksum mismatch")
            checked.append("config")

    return {"ok": not errors, "checked": checked, "errors": errors}


def _resolve_backup_path(filename: str, backup_dir: str | Path | None = None) -> Path:
    if "/" in filename or "\\" in filename or not filename:
        raise ValueError("invalid backup filename")
    root = Path(backup_dir or DEFAULT_BACKUP_DIR)
    path = root / filename
    backup_root = root.resolve()
    resolved = path.resolve()
    if backup_root not in (resolved, *resolved.parents):
        raise ValueError("invalid backup filename")
    return resolved


def _backup_existing_file(path: Path, stamp: str) -> None:
    if not path.exists():
        return
    backup = path.with_name(f"{path.name}.before-restore-{stamp}")
    shutil.copy2(path, backup)


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lippi Ops backup and restore utility")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_parser = subparsers.add_parser("create", help="create a database backup archive")
    create_parser.add_argument("--env-file", default="/etc/lippi-ops/lippi-ops.env")
    create_parser.add_argument("--backup-dir", default=None)
    create_parser.add_argument("--reason", default="manual")
    create_parser.add_argument("--retention-days", type=int, default=None)
    create_parser.add_argument("--no-config", action="store_true")
    create_parser.add_argument("--quiet", action="store_true")

    restore_parser = subparsers.add_parser("restore", help="restore databases from a backup archive")
    restore_parser.add_argument("archive")
    restore_parser.add_argument("--env-file", default="/etc/lippi-ops/lippi-ops.env")
    restore_parser.add_argument("--no-config", action="store_true")
    restore_parser.add_argument("--yes", action="store_true")

    list_parser = subparsers.add_parser("list", help="list backup archives")
    list_parser.add_argument("--backup-dir", default=None)

    args = parser.parse_args(argv)
    if args.command == "create":
        result = create_backup(
            env_file=args.env_file,
            backup_dir=args.backup_dir,
            reason=args.reason,
            include_config=not args.no_config,
            retention_days=args.retention_days,
        )
        smb_result = None
        try:
            from .platform_settings import load_settings, sync_archive_to_smb

            settings = load_settings(mask_secrets=False)
            smb_result = sync_archive_to_smb(result.archive, settings)
        except Exception as exc:
            smb_result = {"enabled": True, "copied": False, "message": str(exc)}
        if not args.quiet:
            _print_json(
                {
                    "archive": str(result.archive),
                    "included_databases": list(result.included_databases),
                    "skipped_databases": list(result.skipped_databases),
                    "smb": smb_result,
                }
            )
        elif smb_result and smb_result.get("enabled") and not smb_result.get("copied"):
            print(f"SMB backup sync skipped: {smb_result.get('message')}", file=sys.stderr)
        return 0
    if args.command == "restore":
        if not args.yes and sys.stdin.isatty():
            answer = input("Restore will overwrite current Lippi Ops databases. Continue? [yes/no] ")
            if answer.strip().lower() != "yes":
                print("restore cancelled")
                return 2
        result = restore_backup(args.archive, env_file=args.env_file, restore_config=not args.no_config)
        _print_json(
            {
                "archive": str(result.archive),
                "restored_databases": list(result.restored_databases),
                "restored_config": result.restored_config,
            }
        )
        return 0
    if args.command == "list":
        _print_json({"backups": [str(path) for path in list_backups(args.backup_dir)]})
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
