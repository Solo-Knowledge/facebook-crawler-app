"""Application service for migrating legacy SQLite state to server stateless schema."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.server.models import (
    CrawlTarget,
    Group,
    GroupAccessGrantModel,
    ProfileAccountModel,
)


@dataclass(frozen=True)
class MigrationResult:
    """Summary of records migrated from legacy SQLite to server schema."""

    profiles_imported: int
    groups_imported: int
    targets_imported: int
    grants_imported: int
    migrated: bool


def import_legacy_sqlite(
    target_path: Path,
    session_factory: SessionFactory,
) -> MigrationResult:
    """Read legacy SQLite state.sqlite and import profiles, groups, and target grants into server database."""
    if target_path.is_file() or target_path.name.endswith(".sqlite"):
        legacy_db_path = target_path
        local_dir = target_path.parent
    else:
        local_dir = target_path
        legacy_db_path = target_path / "state.sqlite"

    if not legacy_db_path.exists():
        return MigrationResult(
            profiles_imported=0,
            groups_imported=0,
            targets_imported=0,
            grants_imported=0,
            migrated=False,
        )

    conn = sqlite3.connect(str(legacy_db_path))
    conn.row_factory = sqlite3.Row
    try:
        try:
            profiles = conn.execute("SELECT * FROM profiles").fetchall()
        except sqlite3.OperationalError:
            profiles = []

        try:
            discovered_groups = conn.execute("SELECT * FROM discovered_groups").fetchall()
        except sqlite3.OperationalError:
            discovered_groups = []

        try:
            target_profiles = conn.execute("SELECT * FROM target_profiles").fetchall()
        except sqlite3.OperationalError:
            target_profiles = []
    finally:
        conn.close()

    profiles_imported = 0
    groups_imported = 0
    targets_imported = 0
    grants_imported = 0

    session = session_factory()
    try:
        now = datetime.now(UTC)
        profile_map: dict[str, ProfileAccountModel] = {}
        for p in profiles:
            p_dict = dict(p)
            if p_dict.get("deleted_at") is not None:
                continue

            prof_id = str(p_dict.get("id") or "")
            fb_acc_id = p_dict.get("facebook_account_id")
            if not fb_acc_id and prof_id:
                profile_meta = local_dir / "profiles" / prof_id / "profile.json"
                if profile_meta.exists():
                    try:
                        raw = json.loads(profile_meta.read_text(encoding="utf-8"))
                        fb_acc_id = raw.get("facebook_account_id")
                    except (json.JSONDecodeError, OSError, TypeError, KeyError):
                        fb_acc_id = None

            if not fb_acc_id:
                continue

            fb_acc_id_str = str(fb_acc_id)
            name = str(p_dict.get("name") or fb_acc_id_str)
            account = session.scalars(
                select(ProfileAccountModel).where(
                    ProfileAccountModel.facebook_account_id == fb_acc_id_str
                )
            ).first()
            if account is None:
                account = ProfileAccountModel(
                    id=uuid4(),
                    facebook_account_id=fb_acc_id_str,
                    display_name=name,
                    status="ACTIVE",
                    first_seen_at=now,
                    last_verified_at=now,
                )
                session.add(account)
                session.flush()
                profiles_imported += 1

            if prof_id:
                profile_map[prof_id] = account
            profile_map[fb_acc_id_str] = account

        group_map: dict[str, Group] = {}
        for g in discovered_groups:
            g_dict = dict(g)
            ext_id = g_dict.get("external_group_id")
            if not ext_id:
                continue
            ext_id_str = str(ext_id)
            group = session.scalars(
                select(Group).where(Group.external_group_id == ext_id_str)
            ).first()
            if group is None:
                name = str(g_dict.get("name") or ext_id_str)
                canonical_url = str(
                    g_dict.get("canonical_url") or f"https://www.facebook.com/groups/{ext_id_str}"
                )
                group = Group(
                    id=uuid4(),
                    external_group_id=ext_id_str,
                    name=name,
                    canonical_url=canonical_url,
                    first_seen_at=now,
                    last_seen_at=now,
                )
                session.add(group)
                session.flush()
                groups_imported += 1

            g_id = g_dict.get("id")
            if g_id:
                group_map[str(g_id)] = group
            group_map[ext_id_str] = group

        for tp in target_profiles:
            tp_dict = dict(tp)
            prof_id = str(tp_dict.get("profile_id") or "")
            ext_grp_id = str(tp_dict.get("external_group_id") or "")
            if not ext_grp_id:
                continue

            group = group_map.get(ext_grp_id)
            if group is None:
                group = session.scalars(
                    select(Group).where(Group.external_group_id == ext_grp_id)
                ).first()
                if group is None:
                    group = Group(
                        id=uuid4(),
                        external_group_id=ext_grp_id,
                        name=ext_grp_id,
                        canonical_url=f"https://www.facebook.com/groups/{ext_grp_id}",
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    session.add(group)
                    session.flush()
                    groups_imported += 1
                group_map[ext_grp_id] = group

            target = session.scalars(
                select(CrawlTarget).where(CrawlTarget.group_id == group.id)
            ).first()
            if target is None:
                enabled_raw = tp_dict.get("enabled")
                enabled = bool(enabled_raw) if enabled_raw is not None else True
                priority_raw = tp_dict.get("priority")
                priority = int(priority_raw) if priority_raw is not None else 100
                target = CrawlTarget(
                    id=uuid4(),
                    group_id=group.id,
                    enabled=enabled,
                    priority=priority,
                    config={},
                    checkpoint={},
                )
                session.add(target)
                session.flush()
                targets_imported += 1

            account = profile_map.get(prof_id)
            if account is not None:
                access_status = str(tp_dict.get("access_status") or "MEMBER")
                existing_grant = session.scalars(
                    select(GroupAccessGrantModel).where(
                        GroupAccessGrantModel.account_id == account.id,
                        GroupAccessGrantModel.group_id == group.id,
                    )
                ).first()
                if existing_grant is None:
                    grant = GroupAccessGrantModel(
                        id=uuid4(),
                        account_id=account.id,
                        group_id=group.id,
                        access_status=access_status,
                        last_verified_at=now,
                    )
                    session.add(grant)
                    grants_imported += 1

        session.commit()
    finally:
        session.close()

    migrated_path = legacy_db_path.with_name(legacy_db_path.name + ".migrated")
    if migrated_path.exists():
        migrated_path.unlink()
    legacy_db_path.rename(migrated_path)

    return MigrationResult(
        profiles_imported=profiles_imported,
        groups_imported=groups_imported,
        targets_imported=targets_imported,
        grants_imported=grants_imported,
        migrated=True,
    )
