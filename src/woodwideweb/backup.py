from __future__ import annotations

import gzip
import os
import re
import shutil
import sqlite3
import time
from pathlib import Path

from .db import verified

PATTERN = re.compile(r"^woodwideweb-\d{8}-\d{6}\.sqlite\.gz$")


def list_backups(directory: Path) -> list[dict]:
    if not directory.is_dir():
        return []
    files = sorted((p for p in directory.iterdir() if PATTERN.match(p.name)), key=lambda p: p.name, reverse=True)
    return [{"name": p.name, "size": p.stat().st_size, "created_at": int(p.stat().st_mtime)} for p in files]


def latest_backup(directory: Path) -> Path | None:
    backups = list_backups(directory)
    return directory / backups[0]["name"] if backups else None


def create(db_path: Path, directory: Path, keep: int) -> Path:
    """Consistent online snapshot, verified, gzip-compressed and written atomically."""
    directory.mkdir(parents=True, exist_ok=True)
    name = time.strftime("woodwideweb-%Y%m%d-%H%M%S.sqlite.gz")
    snapshot = db_path.with_name(f"{db_path.name}.snapshot")
    snapshot.unlink(missing_ok=True)
    try:
        source = sqlite3.connect(db_path, timeout=60)
        target = sqlite3.connect(snapshot)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        if not verified(snapshot):
            raise RuntimeError("snapshot failed the integrity check")
        partial = directory / f"{name}.part"
        with open(snapshot, "rb") as src, gzip.open(partial, "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        with open(partial, "rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(partial, directory / name)
    finally:
        snapshot.unlink(missing_ok=True)
    for old in list_backups(directory)[max(1, keep) :]:
        (directory / old["name"]).unlink(missing_ok=True)
    return directory / name


def restore(backup: Path, db_path: Path) -> None:
    partial = db_path.with_name(f"{db_path.name}.restore")
    with gzip.open(backup, "rb") as src, open(partial, "wb") as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    if not verified(partial):
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"backup {backup.name} failed the integrity check")
    os.replace(partial, db_path)


def main(argv: list[str] | None = None) -> int:
    """Command line for maintenance while the server is stopped: list, create, restore."""
    import argparse

    from .config import Config

    parser = argparse.ArgumentParser(prog="python -m woodwideweb.backup")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the backups in the backup folder")
    commands.add_parser("create", help="write a backup now")
    commands.add_parser("restore", help="replace the database by a backup").add_argument("name")
    args = parser.parse_args(argv)
    cfg = Config.from_env()
    if args.command == "list":
        for item in list_backups(cfg.backup_dir):
            print(f"{item['name']}  {item['size'] / 1e6:8.2f} MB")
        return 0
    if args.command == "create":
        print(create(cfg.db_path, cfg.backup_dir, cfg.backup_keep).name)
        return 0
    source = cfg.backup_dir / args.name
    if not PATTERN.match(args.name) or not source.is_file():
        print(f"no backup named {args.name} in {cfg.backup_dir}")
        return 1
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    if cfg.db_path.exists():
        kept = cfg.db_path.with_name(f"{cfg.db_path.name}.replaced-{time.strftime('%Y%m%d-%H%M%S')}")
        os.replace(cfg.db_path, kept)
        print(f"previous database kept as {kept.name}")
    for suffix in ("-wal", "-shm"):
        cfg.db_path.with_name(cfg.db_path.name + suffix).unlink(missing_ok=True)
    restore(source, cfg.db_path)
    print(f"restored {args.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
