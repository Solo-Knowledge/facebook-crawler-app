"""Server repositories for content, observation, and crawl targets."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import CursorResult, select, update

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.identity import read_database_id
from fbcli.adapters.database.server.models import (
    Actor as ActorModel,
)
from fbcli.adapters.database.server.models import (
    Attachment as AttachmentModel,
)
from fbcli.adapters.database.server.models import (
    AttachmentVersion as AttachmentVersionModel,
)
from fbcli.adapters.database.server.models import (
    Comment as CommentModel,
)
from fbcli.adapters.database.server.models import (
    CrawlAttempt as CrawlAttemptModel,
)
from fbcli.adapters.database.server.models import (
    CrawlLeaseModel,
    GroupAccessGrantModel,
    ProfileAccountModel,
    WorkerProfileModel,
)
from fbcli.adapters.database.server.models import (
    CrawlRun as CrawlRunModel,
)
from fbcli.adapters.database.server.models import (
    CrawlTarget as CrawlTargetModel,
)
from fbcli.adapters.database.server.models import (
    File as FileModel,
)
from fbcli.adapters.database.server.models import (
    Group as GroupModel,
)
from fbcli.adapters.database.server.models import (
    Post as PostModel,
)
from fbcli.adapters.database.server.models import (
    PostObservation as PostObservationModel,
)
from fbcli.adapters.database.server.stateless_repositories import (
    AccessGrantRepository,
    AccountRepository,
    CrawlLeaseRepository,
    WorkerProfileRepository,
    WorkerRepository,
    _ensure_utc,
)
from fbcli.application.ports import LocalRepository
from fbcli.application.runs import RunSummary
from fbcli.domain.crawl import CrawlConfig, UnroutedTarget, WorkItem
from fbcli.domain.errors import CommandError
from fbcli.domain.groups import GroupInfo, Target
from fbcli.domain.observations import Observation, PersistResult, PostDraft
from fbcli.domain.refresh import RefreshDecision
from fbcli.domain.transfers import StagedFile, VerifiedObject, Version


class ContentRepository:
    """Repository accessing server database content and observations."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def ingest_post(
        self,
        attempt_id: UUID,
        group_id: UUID,
        draft: PostDraft,
        observation: Observation,
        storage_id: UUID | None,
        checkpoint: dict[str, object] | None = None,
    ) -> PersistResult:
        """Atomically ingest post, comments, attachments, version, observation, checkpoint, and metrics."""
        if draft.attachments and storage_id is None:
            raise CommandError(
                code="STORAGE_REQUIRED",
                message="Storage location ID required when draft contains attachments",
            )

        def _sync() -> PersistResult:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)

                # 1. Author actor upsert if present
                author_id: UUID | None = None
                if draft.actor:
                    actor_row = session.scalars(
                        select(ActorModel).where(
                            ActorModel.identity_key == draft.actor.identity_key
                        )
                    ).first()
                    if actor_row is None:
                        actor_id = uuid4()
                        actor_row = ActorModel(
                            id=actor_id,
                            identity_key=draft.actor.identity_key,
                            external_actor_id=draft.actor.external_id,
                            canonical_profile_url=draft.actor.url,
                            display_name=draft.actor.name,
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                        session.add(actor_row)
                        session.flush()
                        author_id = actor_id
                    else:
                        author_id = actor_row.id
                        actor_row.last_seen_at = now
                        if draft.actor.external_id:
                            actor_row.external_actor_id = draft.actor.external_id
                        if draft.actor.url:
                            actor_row.canonical_profile_url = draft.actor.url
                        if draft.actor.name:
                            actor_row.display_name = draft.actor.name

                # 2. Post upsert
                post_row = session.scalars(
                    select(PostModel).where(
                        PostModel.group_id == group_id,
                        PostModel.external_post_id == draft.external_id,
                    )
                ).first()

                is_inserted = False
                is_updated = False
                post_id: UUID
                if post_row is None:
                    is_inserted = True
                    post_id = uuid4()
                    post_row = PostModel(
                        id=post_id,
                        group_id=group_id,
                        external_post_id=draft.external_id,
                        author_id=author_id,
                        permalink=draft.permalink,
                        content=draft.content,
                        published_at=draft.published_at,
                        published_at_raw=draft.published_at_raw,
                        time_confidence=draft.time_confidence or "UNKNOWN",
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    session.add(post_row)
                    session.flush()
                else:
                    post_id = post_row.id
                    post_row.last_seen_at = now
                    if author_id is not None:
                        post_row.author_id = author_id
                    if draft.permalink:
                        post_row.permalink = draft.permalink

                    if draft.content is not None and post_row.content != draft.content:
                        post_row.content = draft.content
                        post_row.content_changed_at = now
                        is_updated = True

                    if draft.published_at is not None:
                        post_row.published_at = draft.published_at
                    if draft.published_at_raw is not None:
                        post_row.published_at_raw = draft.published_at_raw
                    if draft.time_confidence and draft.time_confidence != "UNKNOWN":
                        post_row.time_confidence = draft.time_confidence

                # 3. Comments persistence and delayed parent resolve
                comments_inserted = 0
                comments_updated = 0
                comment_id_map: dict[str, UUID] = {}

                for c in draft.comments:
                    c_author_id: UUID | None = None
                    if c.actor:
                        c_actor_row = session.scalars(
                            select(ActorModel).where(
                                ActorModel.identity_key == c.actor.identity_key
                            )
                        ).first()
                        if c_actor_row is None:
                            c_author_id = uuid4()
                            c_actor_row = ActorModel(
                                id=c_author_id,
                                identity_key=c.actor.identity_key,
                                external_actor_id=c.actor.external_id,
                                canonical_profile_url=c.actor.url,
                                display_name=c.actor.name,
                                first_seen_at=now,
                                last_seen_at=now,
                            )
                            session.add(c_actor_row)
                            session.flush()
                        else:
                            c_author_id = c_actor_row.id
                            c_actor_row.last_seen_at = now
                            if c.actor.name:
                                c_actor_row.display_name = c.actor.name

                    comm_row = session.scalars(
                        select(CommentModel).where(
                            CommentModel.post_id == post_id,
                            CommentModel.external_comment_id == c.external_id,
                        )
                    ).first()

                    if comm_row is None:
                        comments_inserted += 1
                        comm_id = uuid4()
                        comm_row = CommentModel(
                            id=comm_id,
                            post_id=post_id,
                            external_comment_id=c.external_id,
                            id_confidence=c.id_confidence,
                            external_parent_comment_id=c.parent_external_id,
                            author_id=c_author_id,
                            permalink=c.permalink,
                            content=c.content,
                            published_at=c.published_at,
                            published_at_raw=c.published_at_raw,
                            time_confidence=c.time_confidence or "UNKNOWN",
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                        session.add(comm_row)
                        session.flush()
                        comment_id_map[c.external_id] = comm_id
                    else:
                        comments_updated += 1
                        comment_id_map[c.external_id] = comm_row.id
                        comm_row.last_seen_at = now
                        if c_author_id is not None:
                            comm_row.author_id = c_author_id
                        if c.permalink:
                            comm_row.permalink = c.permalink
                        if c.content is not None and comm_row.content != c.content:
                            comm_row.content = c.content
                            comm_row.content_changed_at = now
                        if c.published_at is not None:
                            comm_row.published_at = c.published_at
                        if c.published_at_raw is not None:
                            comm_row.published_at_raw = c.published_at_raw
                        if c.parent_external_id:
                            comm_row.external_parent_comment_id = c.parent_external_id

                for c in draft.comments:
                    if c.parent_external_id:
                        parent_id = comment_id_map.get(c.parent_external_id)
                        if parent_id is None:
                            parent_db = session.scalars(
                                select(CommentModel).where(
                                    CommentModel.post_id == post_id,
                                    CommentModel.external_comment_id == c.parent_external_id,
                                )
                            ).first()
                            if parent_db is not None:
                                parent_id = parent_db.id

                        if parent_id is not None:
                            comm_row = session.scalars(
                                select(CommentModel).where(
                                    CommentModel.post_id == post_id,
                                    CommentModel.external_comment_id == c.external_id,
                                )
                            ).first()
                            if comm_row is not None:
                                comm_row.parent_comment_id = parent_id

                # 4. Attachments and AttachmentVersions persistence
                version_ids: list[UUID] = []
                new_versions_count = 0
                for att in draft.attachments:
                    att_row = session.scalars(
                        select(AttachmentModel).where(
                            AttachmentModel.post_id == post_id,
                            AttachmentModel.source_identity_key == att.source_identity_key,
                        )
                    ).first()

                    if att_row is None:
                        att_id = uuid4()
                        att_row = AttachmentModel(
                            id=att_id,
                            post_id=post_id,
                            comment_id=None,
                            source_identity_key=att.source_identity_key,
                            source_attachment_id=att.source_attachment_id,
                            identity_confidence=att.identity_confidence,
                            kind=att.kind,
                            original_filename=att.filename,
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                        session.add(att_row)
                        session.flush()
                    else:
                        att_id = att_row.id
                        att_row.last_seen_at = now
                        if att.filename:
                            att_row.original_filename = att.filename

                    variant_key = att.variant_key or "original"
                    revision_key = att.revision_key or "initial"

                    ver_row = session.scalars(
                        select(AttachmentVersionModel).where(
                            AttachmentVersionModel.attachment_id == att_id,
                            AttachmentVersionModel.variant_key == variant_key,
                            AttachmentVersionModel.revision_key == revision_key,
                        )
                    ).first()

                    if ver_row is None:
                        ver_id = uuid4()
                        ver_row = AttachmentVersionModel(
                            id=ver_id,
                            attachment_id=att_id,
                            variant_key=variant_key,
                            revision_key=revision_key,
                            source_url=att.source_url,
                            source_url_expires_at=att.expires_at,
                            source_page_url=att.source_page_url,
                            storage_location_id=storage_id,
                            transfer_status="PENDING",
                            observed_at=now,
                            updated_at=now,
                        )
                        session.add(ver_row)
                        session.flush()
                        version_ids.append(ver_id)
                        new_versions_count += 1
                    else:
                        version_ids.append(ver_row.id)
                        ver_row.source_url = att.source_url
                        ver_row.source_url_expires_at = att.expires_at
                        ver_row.source_page_url = att.source_page_url
                        ver_row.updated_at = now

                # 5. Observation persistence
                self._record_observation(session, attempt_id, post_id, observation, now)

                # 6. Checkpoint update
                if checkpoint:
                    target_row = session.scalars(
                        select(CrawlTargetModel)
                        .join(
                            CrawlAttemptModel, CrawlAttemptModel.target_id == CrawlTargetModel.id
                        )
                        .where(CrawlAttemptModel.id == attempt_id)
                    ).first()
                    if target_row is not None:
                        target_row.checkpoint = checkpoint

                # 7. Metrics update on crawl attempt
                attempt_row = session.scalars(
                    select(CrawlAttemptModel).where(CrawlAttemptModel.id == attempt_id)
                ).first()
                if attempt_row is not None:
                    current_metrics = dict(attempt_row.metrics or {})
                    posts_val = current_metrics.get("posts_persisted", 0)
                    posts_upd_val = current_metrics.get("posts_updated", 0)
                    comments_val = current_metrics.get("comments_persisted", 0)
                    comments_ins_val = current_metrics.get("comments_inserted", 0)
                    comments_upd_val = current_metrics.get("comments_updated", 0)
                    versions_val = current_metrics.get("versions_persisted", 0)

                    raw_new_ids = current_metrics.get("new_post_ids")
                    new_ids = (
                        [str(x) for x in raw_new_ids] if isinstance(raw_new_ids, list) else []
                    )
                    if is_inserted and str(post_id) not in new_ids:
                        new_ids.append(str(post_id))

                    raw_upd_ids = current_metrics.get("updated_post_ids")
                    upd_ids = (
                        [str(x) for x in raw_upd_ids] if isinstance(raw_upd_ids, list) else []
                    )
                    if is_updated and str(post_id) not in upd_ids:
                        upd_ids.append(str(post_id))

                    current_metrics["posts_persisted"] = (
                        int(posts_val) if isinstance(posts_val, int) else 0
                    ) + (1 if is_inserted else 0)
                    current_metrics["posts_updated"] = (
                        int(posts_upd_val) if isinstance(posts_upd_val, int) else 0
                    ) + (1 if is_updated else 0)
                    current_metrics["comments_persisted"] = (
                        int(comments_val) if isinstance(comments_val, int) else 0
                    ) + comments_inserted
                    current_metrics["comments_inserted"] = (
                        int(comments_ins_val) if isinstance(comments_ins_val, int) else 0
                    ) + comments_inserted
                    current_metrics["comments_updated"] = (
                        int(comments_upd_val) if isinstance(comments_upd_val, int) else 0
                    ) + comments_updated
                    current_metrics["versions_persisted"] = (
                        int(versions_val) if isinstance(versions_val, int) else 0
                    ) + new_versions_count
                    current_metrics["new_post_ids"] = new_ids
                    current_metrics["updated_post_ids"] = upd_ids
                    attempt_row.metrics = current_metrics

                session.commit()
                return PersistResult(
                    post_id=post_id,
                    inserted=is_inserted,
                    updated=is_updated,
                    comments_inserted=comments_inserted,
                    comments_updated=comments_updated,
                    version_ids=tuple(version_ids),
                )
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    def _record_observation(
        self,
        session: Any,
        attempt_id: UUID,
        post_id: UUID,
        observation: Observation,
        now: datetime,
    ) -> None:
        """Record or update post observation for attempt."""
        obs_row = session.scalars(
            select(PostObservationModel).where(
                PostObservationModel.attempt_id == attempt_id,
                PostObservationModel.post_id == post_id,
            )
        ).first()

        if obs_row is None:
            obs_row = PostObservationModel(
                attempt_id=attempt_id,
                post_id=post_id,
                content_outcome=observation.content_outcome,
                comments_outcome=observation.comments_outcome,
                attachments_outcome=observation.attachments_outcome,
                stop_reason=observation.stop_reason,
                evidence=observation.evidence,
                observed_at=now,
            )
            session.add(obs_row)
        else:
            obs_row.content_outcome = observation.content_outcome
            if observation.comments_outcome:
                obs_row.comments_outcome = observation.comments_outcome
            if observation.attachments_outcome:
                obs_row.attachments_outcome = observation.attachments_outcome
            if observation.stop_reason:
                obs_row.stop_reason = observation.stop_reason
            if observation.evidence:
                obs_row.evidence = observation.evidence
            obs_row.observed_at = now
        session.flush()


class FileCatalog:
    """Catalog managing file transfers, attachment versions, and verification plans."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def due(self, now: datetime, limit: int = 100) -> list[Version]:
        """List versions due for transfer, excluding non-retry terminal states."""

        def _sync() -> list[Version]:
            session = self._session_factory()
            try:
                terminal_states = ("READY", "FAILED", "SKIPPED", "UNSUPPORTED")
                stmt = (
                    select(AttachmentVersionModel)
                    .where(AttachmentVersionModel.transfer_status.notin_(terminal_states))
                    .limit(limit)
                )
                rows = session.scalars(stmt).all()
                return [
                    Version(
                        id=r.id,
                        attachment_id=r.attachment_id,
                        file_id=r.file_id,
                        transfer_status=r.transfer_status,
                        source_url=r.source_url,
                        source_page_url=r.source_page_url,
                        expected_sha256=r.expected_sha256,
                        expected_byte_size=r.expected_byte_size,
                        storage_location_id=r.storage_location_id,
                        planned_object_key=r.planned_object_key,
                        variant_key=r.variant_key,
                        revision_key=r.revision_key,
                        retry_count=r.retry_count,
                        next_retry_at=r.next_retry_at,
                        last_error_code=r.last_error_code,
                        last_error_at=r.last_error_at,
                        observed_at=r.observed_at,
                        updated_at=r.updated_at,
                    )
                    for r in rows
                ]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get(self, version_id: UUID) -> Version:
        """Fetch version DTO by version ID."""

        def _sync() -> Version:
            session = self._session_factory()
            try:
                r = session.scalars(
                    select(AttachmentVersionModel).where(AttachmentVersionModel.id == version_id)
                ).first()
                if r is None:
                    raise CommandError(
                        code="VERSION_NOT_FOUND",
                        message=f"Attachment version {version_id} not found",
                    )
                return Version(
                    id=r.id,
                    attachment_id=r.attachment_id,
                    file_id=r.file_id,
                    transfer_status=r.transfer_status,
                    source_url=r.source_url,
                    source_page_url=r.source_page_url,
                    expected_sha256=r.expected_sha256,
                    expected_byte_size=r.expected_byte_size,
                    storage_location_id=r.storage_location_id,
                    planned_object_key=r.planned_object_key,
                    variant_key=r.variant_key,
                    revision_key=r.revision_key,
                    retry_count=r.retry_count,
                    next_retry_at=r.next_retry_at,
                    last_error_code=r.last_error_code,
                    last_error_at=r.last_error_at,
                    observed_at=r.observed_at,
                    updated_at=r.updated_at,
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def record_plan(
        self, version_id: UUID, sha256: str, size: int, object_key: str
    ) -> Version:
        """Record expected sha256, size, and planned object key for version."""

        def _sync() -> Version:
            session = self._session_factory()
            try:
                r = session.scalars(
                    select(AttachmentVersionModel).where(AttachmentVersionModel.id == version_id)
                ).first()
                if r is None:
                    raise CommandError(
                        code="VERSION_NOT_FOUND",
                        message=f"Attachment version {version_id} not found",
                    )
                if (
                    r.expected_sha256 is not None
                    and r.expected_sha256 != sha256
                    and r.transfer_status not in ("READY", "FAILED")
                ):
                    raise CommandError(
                        code="HASH_MISMATCH",
                        message=f"Version {version_id} expected_sha256 mismatch: existing '{r.expected_sha256}', new '{sha256}'",
                    )
                r.expected_sha256 = sha256
                r.expected_byte_size = size
                r.planned_object_key = object_key
                r.updated_at = datetime.now(UTC)
                session.commit()

                return Version(
                    id=r.id,
                    attachment_id=r.attachment_id,
                    file_id=r.file_id,
                    transfer_status=r.transfer_status,
                    source_url=r.source_url,
                    source_page_url=r.source_page_url,
                    expected_sha256=r.expected_sha256,
                    expected_byte_size=r.expected_byte_size,
                    storage_location_id=r.storage_location_id,
                    planned_object_key=r.planned_object_key,
                    variant_key=r.variant_key,
                    revision_key=r.revision_key,
                    retry_count=r.retry_count,
                    next_retry_at=r.next_retry_at,
                    last_error_code=r.last_error_code,
                    last_error_at=r.last_error_at,
                    observed_at=r.observed_at,
                    updated_at=r.updated_at,
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def finish(self, version_id: UUID, verified: VerifiedObject) -> UUID:
        """Atomically link version to file record and mark READY."""

        def _sync() -> UUID:
            session = self._session_factory()
            try:
                ver = session.scalars(
                    select(AttachmentVersionModel).where(AttachmentVersionModel.id == version_id)
                ).first()
                if ver is None:
                    raise CommandError(
                        code="VERSION_NOT_FOUND",
                        message=f"Attachment version {version_id} not found",
                    )

                # Idempotent return if already READY with matching file
                if ver.transfer_status == "READY" and ver.file_id is not None:
                    existing_f = session.scalars(
                        select(FileModel).where(FileModel.id == ver.file_id)
                    ).first()
                    if existing_f is not None and existing_f.sha256 == verified.sha256:
                        return ver.file_id

                # Find or create File record
                file_row = session.scalars(
                    select(FileModel).where(
                        FileModel.storage_location_id == verified.storage_id,
                        FileModel.sha256 == verified.sha256,
                    )
                ).first()

                now = datetime.now(UTC)
                if file_row is None:
                    file_id = uuid4()
                    file_row = FileModel(
                        id=file_id,
                        storage_location_id=verified.storage_id,
                        object_key=verified.object_key,
                        object_version_id=verified.version_id,
                        sha256=verified.sha256,
                        byte_size=verified.byte_size,
                        mime_type=verified.mime_type,
                        etag=verified.etag,
                        verified_at=verified.verified_at or now,
                        created_at=now,
                    )
                    session.add(file_row)
                    session.flush()
                else:
                    file_id = file_row.id
                    if verified.version_id and not file_row.object_version_id:
                        file_row.object_version_id = verified.version_id

                ver.file_id = file_id
                ver.transfer_status = "READY"
                ver.last_error_code = None
                ver.next_retry_at = None
                ver.updated_at = now
                session.commit()
                return file_id
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def set_state(
        self,
        version_id: UUID,
        from_states: Sequence[str] | set[str] | tuple[str, ...],
        to_state: str,
        error_code: str | None = None,
        retry_at: datetime | None = None,
    ) -> bool:
        """Compare-and-set state transition. Returns True if updated."""

        def _sync() -> bool:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                stmt = (
                    update(AttachmentVersionModel)
                    .where(
                        AttachmentVersionModel.id == version_id,
                        AttachmentVersionModel.transfer_status.in_(list(from_states)),
                    )
                    .values(
                        transfer_status=to_state,
                        last_error_code=error_code,
                        last_error_at=now if error_code else None,
                        next_retry_at=retry_at,
                        updated_at=now,
                    )
                )
                result = session.execute(stmt)
                session.commit()
                cursor_result = cast(CursorResult[Any], result)
                return bool(cursor_result.rowcount > 0)
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def source_changed(
        self,
        version_id: UUID,
        staged: StagedFile,
        source_url: str | None,
    ) -> Version:
        """Mark old version FAILED with SOURCE_CHANGED and create successor version."""

        def _sync() -> Version:
            session = self._session_factory()
            try:
                ver = session.scalars(
                    select(AttachmentVersionModel).where(AttachmentVersionModel.id == version_id)
                ).first()
                if ver is None:
                    raise CommandError(
                        code="VERSION_NOT_FOUND",
                        message=f"Attachment version {version_id} not found",
                    )
                if ver.transfer_status == "READY":
                    raise CommandError(
                        code="VERSION_ALREADY_READY",
                        message=f"Cannot change source for READY version {version_id}",
                    )

                now = datetime.now(UTC)
                ver.transfer_status = "FAILED"
                ver.last_error_code = "SOURCE_CHANGED"
                ver.last_error_at = now
                ver.updated_at = now

                new_id = uuid4()
                succ_rev_key = f"{ver.revision_key}_rev_{staged.sha256[:8]}"
                new_row = AttachmentVersionModel(
                    id=new_id,
                    attachment_id=ver.attachment_id,
                    variant_key=ver.variant_key,
                    revision_key=succ_rev_key,
                    source_url=source_url or ver.source_url,
                    source_page_url=ver.source_page_url,
                    transfer_status="PENDING",
                    expected_sha256=staged.sha256,
                    expected_byte_size=staged.byte_size,
                    storage_location_id=ver.storage_location_id,
                    retry_count=0,
                    observed_at=now,
                    updated_at=now,
                )
                session.add(new_row)
                session.commit()

                return Version(
                    id=new_row.id,
                    attachment_id=new_row.attachment_id,
                    file_id=new_row.file_id,
                    transfer_status=new_row.transfer_status,
                    source_url=new_row.source_url,
                    source_page_url=new_row.source_page_url,
                    expected_sha256=new_row.expected_sha256,
                    expected_byte_size=new_row.expected_byte_size,
                    storage_location_id=new_row.storage_location_id,
                    planned_object_key=new_row.planned_object_key,
                    variant_key=new_row.variant_key,
                    revision_key=new_row.revision_key,
                    retry_count=new_row.retry_count,
                    next_retry_at=new_row.next_retry_at,
                    last_error_code=new_row.last_error_code,
                    last_error_at=new_row.last_error_at,
                    observed_at=new_row.observed_at,
                    updated_at=new_row.updated_at,
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_versions(self, limit: int = 100) -> list[Version]:
        """List attachment versions in catalog ordered by observation time descending."""

        def _sync() -> list[Version]:
            session = self._session_factory()
            try:
                stmt = (
                    select(AttachmentVersionModel)
                    .order_by(AttachmentVersionModel.observed_at.desc())
                    .limit(limit)
                )
                rows = session.scalars(stmt).all()
                return [
                    Version(
                        id=r.id,
                        attachment_id=r.attachment_id,
                        file_id=r.file_id,
                        transfer_status=r.transfer_status,
                        source_url=r.source_url,
                        source_page_url=r.source_page_url,
                        expected_sha256=r.expected_sha256,
                        expected_byte_size=r.expected_byte_size,
                        storage_location_id=r.storage_location_id,
                        planned_object_key=r.planned_object_key,
                        variant_key=r.variant_key,
                        revision_key=r.revision_key,
                        retry_count=r.retry_count,
                        next_retry_at=r.next_retry_at,
                        last_error_code=r.last_error_code,
                        last_error_at=r.last_error_at,
                        observed_at=r.observed_at,
                        updated_at=r.updated_at,
                    )
                    for r in rows
                ]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get_file(self, file_id: UUID) -> VerifiedObject:
        """Fetch verified file metadata by file ID."""

        def _sync() -> VerifiedObject:
            session = self._session_factory()
            try:
                r = session.scalars(select(FileModel).where(FileModel.id == file_id)).first()
                if r is None:
                    raise CommandError(
                        code="FILE_NOT_FOUND",
                        message=f"File {file_id} not found",
                    )
                return VerifiedObject(
                    storage_id=r.storage_location_id,
                    object_key=r.object_key,
                    sha256=r.sha256,
                    byte_size=r.byte_size,
                    mime_type=r.mime_type,
                    version_id=r.object_version_id,
                    etag=r.etag,
                    verified_at=r.verified_at,
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


class TargetRepository:
    """Repository managing crawl targets on server database."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def get_database_id(self) -> UUID:
        """Get application database identifier from app_metadata."""
        return await asyncio.to_thread(read_database_id, self._session_factory)

    async def add(self, groups: Sequence[GroupInfo]) -> list[Target]:
        """Register groups as crawl targets idempotently preserving existing state."""

        def _sync() -> list[Target]:
            session = self._session_factory()
            try:
                targets: list[Target] = []
                now = datetime.now(UTC)

                for g in groups:
                    grp = session.scalars(
                        select(GroupModel).where(GroupModel.external_group_id == g.external_id)
                    ).first()

                    if grp is None:
                        grp = GroupModel(
                            id=uuid4(),
                            external_group_id=g.external_id,
                            name=g.name or g.external_id,
                            canonical_url=g.canonical_url
                            or f"https://www.facebook.com/groups/{g.external_id}",
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                        session.add(grp)
                        session.flush()
                    else:
                        grp.last_seen_at = now
                        if g.name:
                            grp.name = g.name
                        if g.canonical_url:
                            grp.canonical_url = g.canonical_url

                    target_row = session.scalars(
                        select(CrawlTargetModel).where(CrawlTargetModel.group_id == grp.id)
                    ).first()

                    if target_row is None:
                        target_row = CrawlTargetModel(
                            id=uuid4(),
                            group_id=grp.id,
                            enabled=True,
                            removed_at=None,
                            priority=100,
                            config={},
                        )
                        session.add(target_row)
                        session.flush()

                    targets.append(
                        Target(
                            id=target_row.id,
                            group_id=grp.id,
                            external_group_id=grp.external_group_id,
                            enabled=target_row.enabled,
                            removed_at=target_row.removed_at,
                            name=grp.name,
                            canonical_url=grp.canonical_url,
                            priority=target_row.priority,
                            config=target_row.config or {},
                        )
                    )

                session.commit()
                return targets
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def set_enabled(self, target_id: UUID, enabled: bool) -> Target:
        """Enable or disable target, clearing removed_at when enabled."""

        def _sync() -> Target:
            session = self._session_factory()
            try:
                target_row = session.scalars(
                    select(CrawlTargetModel).where(CrawlTargetModel.id == target_id)
                ).first()
                if target_row is None:
                    raise CommandError(
                        code="TARGET_NOT_FOUND",
                        message=f"Target {target_id} not found",
                    )
                target_row.enabled = enabled
                if enabled and target_row.removed_at is not None:
                    target_row.removed_at = None

                grp = session.scalars(
                    select(GroupModel).where(GroupModel.id == target_row.group_id)
                ).first()

                session.commit()
                return Target(
                    id=target_row.id,
                    group_id=target_row.group_id,
                    external_group_id=grp.external_group_id if grp else "",
                    enabled=target_row.enabled,
                    removed_at=target_row.removed_at,
                    name=grp.name if grp else None,
                    canonical_url=grp.canonical_url if grp else "",
                    priority=target_row.priority,
                    config=target_row.config or {},
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def remove(self, target_id: UUID) -> Target:
        """Soft-remove target setting removed_at and disabling."""

        def _sync() -> Target:
            session = self._session_factory()
            try:
                target_row = session.scalars(
                    select(CrawlTargetModel).where(CrawlTargetModel.id == target_id)
                ).first()
                if target_row is None:
                    raise CommandError(
                        code="TARGET_NOT_FOUND",
                        message=f"Target {target_id} not found",
                    )
                target_row.removed_at = datetime.now(UTC)
                target_row.enabled = False

                grp = session.scalars(
                    select(GroupModel).where(GroupModel.id == target_row.group_id)
                ).first()

                session.commit()
                return Target(
                    id=target_row.id,
                    group_id=target_row.group_id,
                    external_group_id=grp.external_group_id if grp else "",
                    enabled=target_row.enabled,
                    removed_at=target_row.removed_at,
                    name=grp.name if grp else None,
                    canonical_url=grp.canonical_url if grp else "",
                    priority=target_row.priority,
                    config=target_row.config or {},
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list(self) -> list[Target]:
        """List all registered crawl targets on server."""

        def _sync() -> list[Target]:
            session = self._session_factory()
            try:
                stmt = select(CrawlTargetModel, GroupModel).join(
                    GroupModel, CrawlTargetModel.group_id == GroupModel.id
                )
                rows = session.execute(stmt).all()
                return [
                    Target(
                        id=target_row.id,
                        group_id=grp.id,
                        external_group_id=grp.external_group_id,
                        enabled=target_row.enabled,
                        removed_at=target_row.removed_at,
                        name=grp.name,
                        canonical_url=grp.canonical_url,
                        priority=target_row.priority,
                        config=target_row.config or {},
                    )
                    for target_row, grp in rows
                ]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get_by_selector(self, selector: str) -> Target:
        """Find target by target UUID or external group ID."""

        def _sync() -> Target:
            session = self._session_factory()
            try:
                target_row: CrawlTargetModel | None = None
                try:
                    target_uuid = UUID(selector)
                    target_row = session.scalars(
                        select(CrawlTargetModel).where(CrawlTargetModel.id == target_uuid)
                    ).first()
                except ValueError:
                    pass

                if target_row is None:
                    grp = session.scalars(
                        select(GroupModel).where(GroupModel.external_group_id == selector)
                    ).first()
                    if grp is not None:
                        target_row = session.scalars(
                            select(CrawlTargetModel).where(CrawlTargetModel.group_id == grp.id)
                        ).first()

                if target_row is None:
                    raise CommandError(
                        code="TARGET_NOT_FOUND",
                        message=f"Target '{selector}' not found",
                    )

                grp_match = session.scalars(
                    select(GroupModel).where(GroupModel.id == target_row.group_id)
                ).first()

                return Target(
                    id=target_row.id,
                    group_id=target_row.group_id,
                    external_group_id=grp_match.external_group_id if grp_match else "",
                    enabled=target_row.enabled,
                    removed_at=target_row.removed_at,
                    name=grp_match.name if grp_match else None,
                    canonical_url=grp_match.canonical_url if grp_match else "",
                    priority=target_row.priority,
                    config=target_row.config or {},
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


class PlanningRepository:
    """Concrete server repository for crawl work planning and routing."""

    def __init__(
        self,
        session_factory: SessionFactory,
        local_repo: LocalRepository | Any = None,
        worker_id: UUID | None = None,
        lease_repo: CrawlLeaseRepository | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._local_repo = local_repo
        self._lease_repo = lease_repo or CrawlLeaseRepository(session_factory)

        if worker_id is not None:
            self._worker_id: UUID | None = worker_id
        elif local_repo is not None and hasattr(local_repo, "get_device_id"):
            try:
                self._worker_id = UUID(local_repo.get_device_id())
            except (ValueError, TypeError, AttributeError):
                self._worker_id = None
        else:
            self._worker_id = None

    async def plan(self, config: CrawlConfig, now: datetime) -> list[WorkItem]:
        """Plan work items based on enabled targets and access grants or local routings."""
        items, _ = await self.plan_with_reasons(config, now)
        return items

    async def plan_with_reasons(
        self, config: CrawlConfig, now: datetime
    ) -> tuple[list[WorkItem], list[UnroutedTarget]]:
        """Plan work items and report unrouted targets."""
        now_utc = _ensure_utc(now)

        local_account_pairs: list[tuple[str, UUID]] = []
        if self._local_repo is not None and hasattr(self._local_repo, "list_profiles"):
            try:
                profs_result = self._local_repo.list_profiles()
                if inspect.iscoroutine(profs_result):
                    profs = await profs_result
                else:
                    profs = profs_result
                for p in profs:
                    acc_id = getattr(p, "account_id", None) or getattr(
                        p, "facebook_account_id", None
                    )
                    pid = getattr(p, "id", None) or getattr(p, "profile_id", None)
                    if acc_id and pid:
                        local_account_pairs.append((str(acc_id), UUID(str(pid))))
            except (AttributeError, TypeError, OSError):
                pass

        is_legacy_sqlite = (
            self._worker_id is None
            and not local_account_pairs
            and self._local_repo is not None
            and hasattr(self._local_repo, "list_target_routings")
        )

        if is_legacy_sqlite:
            database_id = await self._get_database_id()
            routings = await self._local_repo.list_target_routings(database_id)
            routing_map = {r.external_group_id: r for r in routings if r.enabled}

            def _sync_legacy() -> tuple[list[WorkItem], list[UnroutedTarget]]:
                session = self._session_factory()
                try:
                    stmt = (
                        select(CrawlTargetModel, GroupModel)
                        .join(GroupModel, CrawlTargetModel.group_id == GroupModel.id)
                        .where(CrawlTargetModel.enabled == True)
                    )
                    rows = session.execute(stmt).all()
                    items: list[WorkItem] = []
                    unrouted: list[UnroutedTarget] = []

                    for target_row, grp in rows:
                        if (
                            not config.all_targets
                            and config.group_ids
                            and grp.external_group_id not in config.group_ids
                            and str(target_row.id) not in config.group_ids
                        ):
                            continue

                        routing = routing_map.get(grp.external_group_id)
                        if not routing:
                            unrouted.append(
                                UnroutedTarget(
                                    target_id=target_row.id,
                                    group_id=grp.id,
                                    external_group_id=grp.external_group_id,
                                    reason="no eligible routing found for group in local repository",
                                )
                            )
                            continue

                        kind = config.mode
                        if kind == "run":
                            kind = "discover"

                        items.append(
                            WorkItem(
                                target_id=target_row.id,
                                group_id=grp.id,
                                profile_id=routing.profile_id,
                                kind=kind,
                                canonical_url=grp.canonical_url,
                                external_group_id=grp.external_group_id,
                            )
                        )
                    return items, unrouted
                finally:
                    session.close()

            return await asyncio.to_thread(_sync_legacy)

        def _sync_server() -> tuple[list[WorkItem], list[UnroutedTarget]]:
            session = self._session_factory()
            try:
                account_to_profile: dict[UUID, UUID] = {}

                if self._worker_id is not None:
                    worker_profiles = session.scalars(
                        select(WorkerProfileModel).where(
                            WorkerProfileModel.worker_id == self._worker_id,
                            WorkerProfileModel.session_status == "READY",
                        )
                    ).all()
                    for wp in worker_profiles:
                        try:
                            account_to_profile[wp.account_id] = UUID(wp.local_profile_key)
                        except ValueError:
                            pass

                for fb_acc_id, pid in local_account_pairs:
                    acc = session.scalars(
                        select(ProfileAccountModel).where(
                            ProfileAccountModel.facebook_account_id == fb_acc_id
                        )
                    ).first()
                    if acc and acc.id not in account_to_profile:
                        account_to_profile[acc.id] = pid

                if config.profile_id:
                    try:
                        req_pid = UUID(config.profile_id)
                        account_to_profile = {
                            aid: pid for aid, pid in account_to_profile.items() if pid == req_pid
                        }
                    except ValueError:
                        account_to_profile = {}

                stmt = (
                    select(CrawlTargetModel, GroupModel)
                    .join(GroupModel, CrawlTargetModel.group_id == GroupModel.id)
                    .where(
                        CrawlTargetModel.enabled == True,
                        CrawlTargetModel.removed_at.is_(None),
                    )
                )
                rows = session.execute(stmt).all()

                lease_stmt = select(CrawlLeaseModel).where(CrawlLeaseModel.expires_at > now_utc)
                if self._worker_id is not None:
                    lease_stmt = lease_stmt.where(CrawlLeaseModel.worker_id != self._worker_id)
                active_leases = {l.target_id: l for l in session.scalars(lease_stmt).all()}

                items: list[WorkItem] = []
                unrouted: list[UnroutedTarget] = []

                for target_row, grp in rows:
                    if (
                        not config.all_targets
                        and config.group_ids
                        and grp.external_group_id not in config.group_ids
                        and str(target_row.id) not in config.group_ids
                    ):
                        continue

                    if target_row.id in active_leases:
                        unrouted.append(
                            UnroutedTarget(
                                target_id=target_row.id,
                                group_id=grp.id,
                                external_group_id=grp.external_group_id,
                                reason="target currently leased by another worker",
                            )
                        )
                        continue

                    grant = None
                    if account_to_profile:
                        grant = session.scalars(
                            select(GroupAccessGrantModel).where(
                                GroupAccessGrantModel.group_id == grp.id,
                                GroupAccessGrantModel.account_id.in_(
                                    list(account_to_profile.keys())
                                ),
                                GroupAccessGrantModel.access_status.in_(
                                    ["MEMBER", "ADMIN", "MODERATOR"]
                                ),
                            )
                        ).first()

                    if grant is None:
                        unrouted.append(
                            UnroutedTarget(
                                target_id=target_row.id,
                                group_id=grp.id,
                                external_group_id=grp.external_group_id,
                                reason="Targets require Facebook accounts not available on this worker",
                            )
                        )
                        continue

                    profile_id = account_to_profile[grant.account_id]
                    kind = config.mode
                    if kind == "run":
                        kind = "discover"

                    items.append(
                        WorkItem(
                            target_id=target_row.id,
                            group_id=grp.id,
                            profile_id=profile_id,
                            kind=kind,
                            canonical_url=grp.canonical_url,
                            external_group_id=grp.external_group_id,
                        )
                    )
                return items, unrouted
            finally:
                session.close()

        return await asyncio.to_thread(_sync_server)

    async def get_due_comment_posts(
        self, group_id: UUID, limit: int, now: datetime
    ) -> list[tuple[UUID, str, str, int | None, int]]:
        """Fetch posts due for comment refresh (post_id, external_post_id, permalink, interval, failures)."""

        def _sync() -> list[tuple[UUID, str, str, int | None, int]]:
            session = self._session_factory()
            try:
                stmt = (
                    select(PostModel)
                    .where(PostModel.group_id == group_id)
                    .where(
                        (PostModel.next_comment_crawl_at.is_(None))
                        | (PostModel.next_comment_crawl_at <= now)
                    )
                    .order_by(
                        PostModel.last_activity_observed_at.desc().nullslast(),
                        PostModel.next_comment_crawl_at.asc().nullsfirst(),
                    )
                    .limit(limit)
                )
                rows = session.scalars(stmt).all()
                return [
                    (
                        p.id,
                        p.external_post_id,
                        p.permalink,
                        p.comment_refresh_interval_minutes,
                        p.comment_failure_count,
                    )
                    for p in rows
                ]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def update_post_refresh_decision(
        self,
        post_id: UUID,
        outcome: str,
        decision: RefreshDecision,
        now: datetime,
    ) -> None:
        """Update post next_comment_crawl_at, interval, and failures."""

        def _sync() -> None:
            session = self._session_factory()
            try:
                p = session.scalars(select(PostModel).where(PostModel.id == post_id)).first()
                if p is not None:
                    p.last_comment_attempt_at = now
                    p.last_comment_outcome = outcome
                    p.next_comment_crawl_at = decision.next_at
                    p.comment_refresh_interval_minutes = decision.interval_minutes
                    p.comment_failure_count = decision.failures
                    session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def _get_database_id(self) -> UUID:
        return await asyncio.to_thread(read_database_id, self._session_factory)


class RunRepositoryAdapter:
    """Concrete implementation of RunRepository port."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def start(
        self,
        command: str,
        config: dict[str, object],
        installation_id: str,
    ) -> UUID:
        run_id = uuid4()
        now = datetime.now(UTC)

        def _sync() -> UUID:
            session = self._session_factory()
            try:
                run_row = CrawlRunModel(
                    id=run_id,
                    installation_id=installation_id,
                    command=command,
                    effective_config=config,
                    runtime_status="RUNNING",
                    started_at=now,
                    summary={},
                )
                session.add(run_row)
                session.commit()
                return run_id
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def attempt(
        self,
        run_id: UUID,
        work: object,
        number: int,
    ) -> UUID:
        attempt_id = uuid4()
        now = datetime.now(UTC)
        target_id = getattr(work, "target_id", uuid4())
        kind = getattr(work, "kind", "discover")
        profile_id = str(getattr(work, "profile_id", "default"))

        def _sync() -> UUID:
            session = self._session_factory()
            try:
                att_row = CrawlAttemptModel(
                    id=attempt_id,
                    run_id=run_id,
                    target_id=target_id,
                    attempt_number=number,
                    profile_reference=profile_id,
                    work_kind=kind.upper(),
                    runtime_status="RUNNING",
                    started_at=now,
                    metrics={},
                )
                session.add(att_row)
                session.commit()
                return attempt_id
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def finish_attempt(
        self,
        attempt_id: UUID,
        status: str,
        metrics: dict[str, object] | None = None,
    ) -> None:
        now = datetime.now(UTC)

        def _sync() -> None:
            session = self._session_factory()
            try:
                att_row = session.scalars(
                    select(CrawlAttemptModel).where(CrawlAttemptModel.id == attempt_id)
                ).first()
                if att_row is not None:
                    att_row.runtime_status = status
                    att_row.finished_at = now
                    if metrics is not None:
                        curr = dict(att_row.metrics or {})
                        curr.update(metrics)
                        att_row.metrics = curr
                    session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def summary(self, run_id: UUID) -> RunSummary:
        def _sync() -> RunSummary:
            session = self._session_factory()
            try:
                run_row = session.scalars(
                    select(CrawlRunModel).where(CrawlRunModel.id == run_id)
                ).first()
                if run_row is None:
                    raise CommandError(code="RUN_NOT_FOUND", message=f"Run {run_id} not found")

                attempts = session.scalars(
                    select(CrawlAttemptModel).where(CrawlAttemptModel.run_id == run_id)
                ).all()

                total_posts = 0
                total_posts_updated = 0
                total_comments = 0
                total_comments_inserted = 0
                total_comments_updated = 0
                new_post_ids_list: list[str] = []
                updated_post_ids_list: list[str] = []

                for att in attempts:
                    m = att.metrics or {}
                    val_p = m.get("posts_persisted", 0)
                    val_pu = m.get("posts_updated", 0)
                    val_c = m.get("comments_persisted", 0)
                    val_ci = m.get("comments_inserted", 0)
                    val_cu = m.get("comments_updated", 0)
                    total_posts += (
                        int(val_p) if isinstance(val_p, (int, str)) and str(val_p).isdigit() else 0
                    )
                    total_posts_updated += (
                        int(val_pu)
                        if isinstance(val_pu, (int, str)) and str(val_pu).isdigit()
                        else 0
                    )
                    total_comments += (
                        int(val_c) if isinstance(val_c, (int, str)) and str(val_c).isdigit() else 0
                    )
                    total_comments_inserted += (
                        int(val_ci)
                        if isinstance(val_ci, (int, str)) and str(val_ci).isdigit()
                        else 0
                    )
                    total_comments_updated += (
                        int(val_cu)
                        if isinstance(val_cu, (int, str)) and str(val_cu).isdigit()
                        else 0
                    )
                    raw_new_m = m.get("new_post_ids")
                    if isinstance(raw_new_m, (list, tuple)):
                        for pid in raw_new_m:
                            pid_str = str(pid)
                            if pid_str not in new_post_ids_list:
                                new_post_ids_list.append(pid_str)
                    raw_upd_m = m.get("updated_post_ids")
                    if isinstance(raw_upd_m, (list, tuple)):
                        for pid in raw_upd_m:
                            pid_str = str(pid)
                            if pid_str not in updated_post_ids_list:
                                updated_post_ids_list.append(pid_str)

                completeness = "COMPLETE" if run_row.runtime_status == "COMPLETED" else "PARTIAL"
                attachment_counts = {"READY": 0}
                stop_reasons = ("END_OF_FEED",)

                has_summary_counts = False
                has_summary_ci = False
                has_summary_cu = False

                if run_row.summary and isinstance(run_row.summary, dict):
                    counts = run_row.summary.get("committed_counts", {})
                    if isinstance(counts, dict):
                        has_summary_counts = True
                        cp = counts.get("posts", 0)
                        cpu = counts.get("posts_updated", 0)
                        cc = counts.get("comments", 0)
                        tot_p = int(cp) if isinstance(cp, (int, str)) and str(cp).isdigit() else 0
                        tot_pu = (
                            int(cpu) if isinstance(cpu, (int, str)) and str(cpu).isdigit() else 0
                        )
                        tot_c = int(cc) if isinstance(cc, (int, str)) and str(cc).isdigit() else 0
                        total_posts = max(total_posts, tot_p)
                        total_posts_updated = max(total_posts_updated, tot_pu)
                        total_comments = max(total_comments, tot_c)

                        if "comments_inserted" in counts:
                            has_summary_ci = True
                            cci = counts["comments_inserted"]
                            tot_ci = (
                                int(cci)
                                if isinstance(cci, (int, str)) and str(cci).isdigit()
                                else 0
                            )
                            total_comments_inserted = max(total_comments_inserted, tot_ci)

                        if "comments_updated" in counts:
                            has_summary_cu = True
                            ccu = counts["comments_updated"]
                            tot_cu = (
                                int(ccu)
                                if isinstance(ccu, (int, str)) and str(ccu).isdigit()
                                else 0
                            )
                            total_comments_updated = max(total_comments_updated, tot_cu)

                    raw_sum_new = run_row.summary.get("new_post_ids")
                    if isinstance(raw_sum_new, (list, tuple)):
                        for pid in raw_sum_new:
                            pid_str = str(pid)
                            if pid_str not in new_post_ids_list:
                                new_post_ids_list.append(pid_str)

                    raw_sum_upd = run_row.summary.get("updated_post_ids")
                    if isinstance(raw_sum_upd, (list, tuple)):
                        for pid in raw_sum_upd:
                            pid_str = str(pid)
                            if pid_str not in updated_post_ids_list:
                                updated_post_ids_list.append(pid_str)

                    if "completeness" in run_row.summary:
                        completeness = str(run_row.summary["completeness"])
                    if "attachment_counts" in run_row.summary and isinstance(
                        run_row.summary["attachment_counts"], dict
                    ):
                        attachment_counts = dict(run_row.summary["attachment_counts"])
                    if "stop_reasons" in run_row.summary and isinstance(
                        run_row.summary["stop_reasons"], (list, tuple)
                    ):
                        stop_reasons = tuple(run_row.summary["stop_reasons"])

                if has_summary_counts and not has_summary_ci and not has_summary_cu:
                    total_comments_inserted = total_comments
                    total_comments_updated = 0
                elif (
                    not has_summary_counts
                    and total_comments_inserted == 0
                    and total_comments_updated == 0
                    and total_comments > 0
                ):
                    total_comments_inserted = total_comments

                if total_comments == 0 and (
                    total_comments_inserted > 0 or total_comments_updated > 0
                ):
                    total_comments = total_comments_inserted + total_comments_updated

                status = run_row.runtime_status
                if completeness in ("PARTIAL", "UNVERIFIED"):
                    exit_code = 3
                elif status in ("FAILED", "UNKNOWN") or completeness == "FAILED":
                    exit_code = 1
                elif status == "CANCELLED":
                    exit_code = 130
                elif status == "COMPLETED" and completeness == "COMPLETE":
                    exit_code = 0
                else:
                    exit_code = 0 if status == "COMPLETED" else 1

                return RunSummary(
                    run_id=run_id,
                    runtime_status=status,
                    completeness=completeness,
                    committed_counts={
                        "posts": total_posts,
                        "posts_updated": total_posts_updated,
                        "comments": total_comments,
                        "comments_inserted": total_comments_inserted,
                        "comments_updated": total_comments_updated,
                    },
                    attachment_counts=attachment_counts,
                    stop_reasons=stop_reasons,
                    exit_code=exit_code,
                    new_post_ids=tuple(new_post_ids_list),
                    updated_post_ids=tuple(updated_post_ids_list),
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def finish(
        self,
        run_id: UUID,
        status: str,
        summary: dict[str, object] | RunSummary,
    ) -> None:
        now = datetime.now(UTC)

        def _sync() -> None:
            session = self._session_factory()
            try:
                run_row = session.scalars(
                    select(CrawlRunModel).where(CrawlRunModel.id == run_id)
                ).first()
                if run_row is not None:
                    run_row.runtime_status = status
                    run_row.finished_at = now
                    if isinstance(summary, RunSummary):
                        run_row.summary = {
                            "runtime_status": summary.runtime_status,
                            "completeness": summary.completeness,
                            "committed_counts": summary.committed_counts,
                            "attachment_counts": summary.attachment_counts,
                            "stop_reasons": list(summary.stop_reasons),
                            "new_post_ids": list(summary.new_post_ids),
                            "updated_post_ids": list(summary.updated_post_ids),
                        }
                    elif isinstance(summary, dict):
                        run_row.summary = summary
                    session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def list_runs(self, limit: int = 50) -> list[RunSummary]:
        def _sync() -> list[UUID]:
            session = self._session_factory()
            try:
                rows = session.scalars(
                    select(CrawlRunModel).order_by(CrawlRunModel.started_at.desc()).limit(limit)
                ).all()
                return [r.id for r in rows]
            finally:
                session.close()

        run_ids = await asyncio.to_thread(_sync)
        summaries: list[RunSummary] = []
        for rid in run_ids:
            try:
                summaries.append(await self.summary(rid))
            except CommandError:
                pass
        return summaries

    async def get_effective_config(self, run_id: UUID) -> dict[str, object]:
        def _sync() -> dict[str, object]:
            session = self._session_factory()
            try:
                r = session.scalars(
                    select(CrawlRunModel).where(CrawlRunModel.id == run_id)
                ).first()
                if r is None or not r.effective_config:
                    return {}
                return dict(r.effective_config)
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


RunRepository = RunRepositoryAdapter

__all__ = [
    "AccessGrantRepository",
    "AccountRepository",
    "ContentRepository",
    "CrawlLeaseRepository",
    "PlanningRepository",
    "RunRepository",
    "RunRepositoryAdapter",
    "TargetRepository",
    "WorkerProfileRepository",
    "WorkerRepository",
]
