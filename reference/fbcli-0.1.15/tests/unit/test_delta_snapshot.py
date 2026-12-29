import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine

from fbcli.adapters.database.server.models import Group, ServerBase
from tests.support.delta_snapshot import DatabaseSnapshot


def test_database_snapshot_captures_diff(tmp_path: Path) -> None:
    db_path = tmp_path / "test_snapshot.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    ServerBase.metadata.create_all(engine)

    snapshot = DatabaseSnapshot(engine)
    before = snapshot.capture()
    assert before.posts_count == 0
    assert before.groups_count == 0

    now = datetime.now(UTC)
    with engine.begin() as conn:
        conn.execute(
            Group.__table__.insert().values(
                id=uuid.uuid4(),
                external_group_id="grp-1",
                canonical_url="https://facebook.com/groups/grp-1",
                name="Test Group",
                first_seen_at=now,
                last_seen_at=now,
            )
        )

    after = snapshot.capture()
    diff = snapshot.diff(before, after)
    assert diff.groups_delta == 1
    assert diff.posts_delta == 0
