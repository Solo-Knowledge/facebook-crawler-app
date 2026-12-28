"""Parametrized contract tests for spec §10 server schema."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from tests.support.services import fixture_stack

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("docker_available")]


@pytest.fixture(scope="module")
def postgres_engine(tmp_path_factory):
    from fbcli.adapters.database.migration import migrate_server

    with fixture_stack(tmp_path_factory.mktemp("postgres-schema"), services=["postgres"]) as stack:
        assert stack.postgres_url is not None
        sa_url = stack.postgres_url.replace("postgresql://", "postgresql+psycopg://")
        engine = create_engine(sa_url)
        try:
            migrate_server(sa_url)
            yield engine
        finally:
            engine.dispose()


def test_app_metadata_singleton(postgres_engine) -> None:
    from fbcli.adapters.database.server.models import AppMetadata

    session_cls = sessionmaker(bind=postgres_engine)
    with session_cls() as session:
        rows = session.scalars(select(AppMetadata)).all()
        assert len(rows) == 1
        assert rows[0].database_id is not None


def test_group_external_id_unique(postgres_engine) -> None:
    from fbcli.adapters.database.server.models import Group

    session_cls = sessionmaker(bind=postgres_engine)
    now = datetime.now(UTC)
    ext_id = f"ext-grp-{uuid.uuid4().hex[:8]}"

    with session_cls() as session:
        grp1 = Group(
            id=uuid.uuid4(),
            external_group_id=ext_id,
            name="Test 1",
            canonical_url="https://fb.com/1",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp1)
        session.commit()

    with session_cls() as session:
        grp2 = Group(
            id=uuid.uuid4(),
            external_group_id=ext_id,
            name="Test 2",
            canonical_url="https://fb.com/2",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp2)
        with pytest.raises(IntegrityError):
            session.commit()


def test_attachment_owner_xor_constraint(postgres_engine) -> None:
    from fbcli.adapters.database.server.models import Attachment, Group, Post

    session_cls = sessionmaker(bind=postgres_engine)
    now = datetime.now(UTC)

    with session_cls() as session:
        grp = Group(
            id=uuid.uuid4(),
            external_group_id=f"g-{uuid.uuid4()}",
            name="G",
            canonical_url="u",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        post = Post(
            id=uuid.uuid4(),
            group_id=grp.id,
            external_post_id=f"p-{uuid.uuid4()}",
            permalink="https://fb.com/p",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(post)
        session.commit()

        # Both post_id and comment_id NULL -> violates XOR
        att_neither = Attachment(
            id=uuid.uuid4(),
            post_id=None,
            comment_id=None,
            source_identity_key="k1",
            identity_confidence="EXACT",
            kind="IMAGE",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(att_neither)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_attachment_owner_xor_both_non_null(postgres_engine) -> None:
    from fbcli.adapters.database.server.models import Attachment, Comment, Group, Post

    session_cls = sessionmaker(bind=postgres_engine)
    now = datetime.now(UTC)

    with session_cls() as session:
        grp = Group(
            id=uuid.uuid4(),
            external_group_id=f"g-xor-{uuid.uuid4()}",
            name="G-XOR",
            canonical_url="https://fb.com/xor",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        post = Post(
            id=uuid.uuid4(),
            group_id=grp.id,
            external_post_id=f"p-xor-{uuid.uuid4()}",
            permalink="https://fb.com/p-xor",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(post)
        session.commit()

        comm = Comment(
            id=uuid.uuid4(),
            post_id=post.id,
            external_comment_id=f"c-xor-{uuid.uuid4()}",
            id_confidence="EXACT",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(comm)
        session.commit()

        # Both post_id and comment_id NOT NULL -> violates XOR
        att_both = Attachment(
            id=uuid.uuid4(),
            post_id=post.id,
            comment_id=comm.id,
            source_identity_key="k-both",
            identity_confidence="EXACT",
            kind="IMAGE",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(att_both)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_app_metadata_stable_on_reinit(postgres_engine) -> None:
    from fbcli.adapters.database.migration import migrate_server
    from fbcli.adapters.database.server.models import AppMetadata

    # Run migration again on existing engine with unmasked password
    db_url = postgres_engine.url.render_as_string(hide_password=False)
    migrate_server(db_url)

    session_cls = sessionmaker(bind=postgres_engine)
    with session_cls() as session:
        rows = session.scalars(select(AppMetadata)).all()
        assert len(rows) == 1
        assert rows[0].database_id is not None


def test_parent_comment_composite_fk_same_post(postgres_engine) -> None:
    from fbcli.adapters.database.server.models import Comment, Group, Post

    session_cls = sessionmaker(bind=postgres_engine)
    now = datetime.now(UTC)

    with session_cls() as session:
        grp = Group(
            id=uuid.uuid4(),
            external_group_id=f"g-{uuid.uuid4()}",
            name="G",
            canonical_url="u",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        post1 = Post(
            id=uuid.uuid4(),
            group_id=grp.id,
            external_post_id=f"p1-{uuid.uuid4()}",
            permalink="https://fb.com/p1",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        post2 = Post(
            id=uuid.uuid4(),
            group_id=grp.id,
            external_post_id=f"p2-{uuid.uuid4()}",
            permalink="https://fb.com/p2",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add_all([post1, post2])
        session.commit()

        # Comment on post1
        c1 = Comment(
            id=uuid.uuid4(),
            post_id=post1.id,
            external_comment_id=f"c1-{uuid.uuid4()}",
            id_confidence="EXACT",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(c1)
        session.commit()

        # Attempt to create reply on post2 referencing c1 (which belongs to post1) -> must fail!
        c_invalid = Comment(
            id=uuid.uuid4(),
            post_id=post2.id,
            parent_comment_id=c1.id,
            external_comment_id=f"c2-{uuid.uuid4()}",
            id_confidence="EXACT",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(c_invalid)
        with pytest.raises(IntegrityError):
            session.commit()
