"""Stateless server schema contracts, exercised through models and migrations."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import DateTime, String, Uuid, create_engine, inspect, select, text
from sqlalchemy.dialects import mssql, postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from fbcli.adapters.database.server import models

TABLES = {
    "worker_nodes",
    "profile_accounts",
    "worker_profiles",
    "group_access_grants",
    "crawl_leases",
}


def migration_config() -> Config:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[2] / "migrations/server")
    )
    return config


@pytest.fixture(params=["models", "migration"])
def db_session(request: pytest.FixtureRequest) -> Iterator[Session]:
    engine = create_engine("sqlite://")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        if request.param == "models":
            assert TABLES <= models.ServerBase.metadata.tables.keys()
            models.ServerBase.metadata.create_all(engine)
        else:
            config = migration_config()
            config.attributes["connection"] = engine
            command.upgrade(config, "head")
            assert TABLES <= set(inspect(engine).get_table_names())
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


@pytest.fixture
def populated(db_session: Session) -> Session:
    now = datetime.now(UTC)
    worker = models.WorkerNodeModel(id=uuid4(), hostname="test-worker", last_heartbeat_at=now)
    account = models.ProfileAccountModel(
        id=uuid4(), facebook_account_id="123456", first_seen_at=now
    )
    group = models.Group(
        id=uuid4(),
        external_group_id="group-1",
        name="Group",
        canonical_url="https://www.facebook.com/groups/group-1",
        first_seen_at=now,
        last_seen_at=now,
    )
    db_session.add_all([worker, account, group])
    db_session.flush()
    target = models.CrawlTarget(id=uuid4(), group_id=group.id)
    db_session.add(target)
    db_session.flush()
    db_session.add_all(
        [
            models.WorkerProfileModel(
                id=uuid4(),
                worker_id=worker.id,
                account_id=account.id,
                local_profile_key="local-profile",
                session_status="READY",
                last_checked_at=now,
            ),
            models.GroupAccessGrantModel(
                id=uuid4(),
                account_id=account.id,
                group_id=group.id,
                access_status="MEMBER",
                last_verified_at=now,
            ),
            models.CrawlLeaseModel(
                target_id=target.id,
                worker_id=worker.id,
                account_id=account.id,
                mode="discover",
                lease_token="lease-token",
                acquired_at=now,
                expires_at=now + timedelta(minutes=15),
            ),
        ]
    )
    db_session.commit()
    return db_session


def test_models_round_trip(populated: Session) -> None:
    worker = populated.scalars(select(models.WorkerNodeModel)).one()
    account = populated.scalars(select(models.ProfileAccountModel)).one()
    profile = populated.scalars(select(models.WorkerProfileModel)).one()
    grant = populated.scalars(select(models.GroupAccessGrantModel)).one()
    lease = populated.scalars(select(models.CrawlLeaseModel)).one()
    assert worker.hostname == "test-worker"
    assert worker.created_at is not None
    assert worker.installation_label is None
    assert account.status == "ACTIVE"
    assert account.display_name is None
    assert account.last_verified_at is None
    assert profile.worker_id == lease.worker_id == worker.id
    assert profile.account_id == grant.account_id == lease.account_id == account.id
    assert profile.local_profile_key == "local-profile"
    assert profile.session_status == "READY"
    assert grant.access_status == "MEMBER"
    assert lease.mode == "discover"
    assert lease.lease_token == "lease-token"
    assert lease.expires_at - lease.acquired_at == timedelta(minutes=15)


@pytest.mark.parametrize("table_name", sorted(TABLES - {"worker_nodes"}))
def test_unique_identity_rejects_duplicate(populated: Session, table_name: str) -> None:
    table = models.ServerBase.metadata.tables[table_name]
    row = dict(populated.execute(select(table)).mappings().one())
    if "id" in row:
        row["id"] = uuid4()
    with pytest.raises(IntegrityError):
        populated.execute(table.insert().values(**row))
    populated.rollback()


@pytest.mark.parametrize(
    "table_name,column",
    [
        ("worker_profiles", "worker_id"),
        ("worker_profiles", "account_id"),
        ("group_access_grants", "account_id"),
        ("group_access_grants", "group_id"),
        ("crawl_leases", "target_id"),
        ("crawl_leases", "worker_id"),
        ("crawl_leases", "account_id"),
    ],
)
def test_foreign_keys_reject_missing_parent(
    populated: Session, table_name: str, column: str
) -> None:
    table = models.ServerBase.metadata.tables[table_name]
    with pytest.raises(IntegrityError):
        populated.execute(table.update().values({column: uuid4()}))
    populated.rollback()


@pytest.mark.parametrize(
    "parent,children",
    [
        ("worker_nodes", ["worker_profiles"]),
        ("profile_accounts", ["worker_profiles", "group_access_grants"]),
        ("groups", ["group_access_grants", "crawl_leases"]),
        ("crawl_targets", ["crawl_leases"]),
    ],
)
def test_parent_delete_cascades(populated: Session, parent: str, children: list[str]) -> None:
    metadata = models.ServerBase.metadata
    if parent in {"worker_nodes", "profile_accounts"}:
        populated.execute(metadata.tables["crawl_leases"].delete())
    populated.execute(metadata.tables[parent].delete())
    for child in children:
        assert populated.execute(select(metadata.tables[child])).first() is None


@pytest.mark.parametrize("parent", ["worker_nodes", "profile_accounts"])
def test_active_lease_blocks_parent_delete(populated: Session, parent: str) -> None:
    with pytest.raises(IntegrityError):
        populated.execute(models.ServerBase.metadata.tables[parent].delete())
    populated.rollback()


def test_status_has_database_default(db_session: Session) -> None:
    db_session.execute(
        text(
            "INSERT INTO profile_accounts (id, facebook_account_id, first_seen_at) VALUES (:id, 'default-account', :now)"
        ),
        {"id": uuid4().hex, "now": datetime.now(UTC).isoformat()},
    )
    assert db_session.scalar(text("SELECT status FROM profile_accounts")) == "ACTIVE"


@pytest.mark.parametrize("dialect", [postgresql.dialect, mssql.dialect])
def test_column_contracts_compile_for_server_dialects(dialect: type[Dialect]) -> None:
    assert TABLES <= models.ServerBase.metadata.tables.keys()
    nullable = {
        ("worker_nodes", "installation_label"),
        ("profile_accounts", "display_name"),
        ("profile_accounts", "last_verified_at"),
    }
    lengths = {
        "hostname": 255,
        "installation_label": 255,
        "facebook_account_id": 128,
        "display_name": 255,
        "status": 64,
        "local_profile_key": 128,
        "session_status": 64,
        "access_status": 64,
        "mode": 64,
        "lease_token": 64,
    }
    for name in TABLES:
        table = models.ServerBase.metadata.tables[name]
        ddl = str(CreateTable(table).compile(dialect=dialect()))
        assert "UNIQUEIDENTIFIER" in ddl if dialect.name == "mssql" else "UUID" in ddl
        assert (
            "DATETIMEOFFSET" in ddl
            if dialect.name == "mssql"
            else "TIMESTAMP WITH TIME ZONE" in ddl
        )
        for column in table.columns:
            assert column.nullable == ((name, column.name) in nullable)
            if column.name.endswith("_at"):
                assert isinstance(column.type, DateTime) and column.type.timezone
            elif column.name in lengths:
                assert (
                    isinstance(column.type, String) and column.type.length == lengths[column.name]
                )
            else:
                assert isinstance(column.type, Uuid) and column.type.as_uuid


def test_migration_upgrade_downgrade_preserves_existing_data() -> None:
    engine = create_engine("sqlite://")
    config = migration_config()
    config.attributes["connection"] = engine
    try:
        command.upgrade(config, "s001_initial")
        with engine.connect() as connection:
            original: object = connection.execute(
                text("SELECT database_id FROM app_metadata")
            ).scalar_one()
            initial_tables = set(inspect(connection).get_table_names())
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == "s002_stateless_architecture"
            )
            assert set(inspect(connection).get_table_names()) == initial_tables | TABLES
        command.downgrade(config, "s001_initial")
        with engine.connect() as connection:
            assert set(inspect(connection).get_table_names()) == initial_tables
            assert connection.scalar(text("SELECT database_id FROM app_metadata")) == original
        command.upgrade(config, "head")
        assert TABLES <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
