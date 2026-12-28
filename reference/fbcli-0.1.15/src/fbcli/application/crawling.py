"""Application crawling service and work planning implementation."""

from __future__ import annotations

import asyncio
import random
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fbcli.application.ports import LocalRepository, PlanningRepository
from fbcli.application.runs import RunRepository, RunSummary
from fbcli.domain.crawl import CrawlConfig, WorkItem
from fbcli.domain.observations import Observation, PostDraft
from fbcli.domain.refresh import refresh_due


def combine_completeness(current: str, new_val: str) -> str:
    """Combine run completeness outcomes respecting precedence: FAILED > UNVERIFIED > PARTIAL > COMPLETE."""
    order = {
        "FAILED": 4,
        "UNVERIFIED": 3,
        "PARTIAL": 2,
        "COMPLETE": 1,
        "NOT_REQUESTED": 0,
    }
    curr_rank = order.get(current, 1)
    new_rank = order.get(new_val, 1)
    return current if curr_rank >= new_rank else new_val


def _format_post_snippet(content: str | None, max_words: int = 12) -> str:
    """Extract first words normalized to a single line."""
    if not content:
        return ""
    words = content.split()
    snippet = " ".join(words[:max_words])
    return " ".join(snippet.split())


def _sanitize_error_message(exc: Exception) -> str:
    """Sanitize exception message to avoid exposing raw credentials in diagnostics."""
    msg = str(exc)
    msg = re.sub(
        r"([A-Za-z0-9_]*(?:SECRET|PASSWORD|TOKEN|KEY|PASS)[A-Za-z0-9_]*)=([^\s\)\],]+)",
        r"\1=***",
        msg,
        flags=re.IGNORECASE,
    )
    msg = re.sub(r"://([^:]+):([^@]+)@", r"://\1:***@", msg)
    msg = re.sub(r"\b(c_user|xs|fr|sb|datr)=([^;\s\)\],]+)", r"\1=***", msg)
    return msg


class CrawlService:
    """Application service orchestrating finite discovery, activity, and comment refresh runs."""

    def __init__(
        self,
        planning_repo: PlanningRepository,
        run_repo: RunRepository,
        content_repo: Any,
        local_repo: LocalRepository,
        browser: Any,
        storage_id: UUID | None,
        installation_id: str,
        transfer_service: Any | None = None,
        reconciliation_service: Any | None = None,
    ) -> None:
        self._planning_repo = planning_repo
        self._run_repo = run_repo
        self._content_repo = content_repo
        self._local_repo = local_repo
        self._browser = browser
        self._storage_id = storage_id
        self._installation_id = installation_id
        self._transfer_service = transfer_service
        self._reconciliation_service = reconciliation_service
        self._semaphore = asyncio.Semaphore(2)  # browser cap 2
        self._profile_locks: dict[UUID, asyncio.Lock] = {}
        self._pending_transfer_tasks: set[asyncio.Task[Any]] = set()

    async def _sync_and_prune(
        self,
        stage_name: str,
        progress_callback: Callable[[str], None] | None = None,
    ) -> dict[str, int]:
        """Synchronize attachments to storage and prune staging files after stage completion."""
        counts = {"READY": 0, "FAILED": 0}
        if self._transfer_service is None:
            return counts

        # Wait for any in-flight background transfer tasks from this stage to finish
        if self._pending_transfer_tasks:
            tasks_to_wait = list(self._pending_transfer_tasks)
            self._pending_transfer_tasks.clear()
            await asyncio.gather(*tasks_to_wait, return_exceptions=True)

        if progress_callback:
            progress_callback(
                f"🔄 [Giai đoạn: {stage_name}] Bắt đầu đồng bộ tệp đính kèm lên file storage..."
            )

        try:
            results = await self._transfer_service.recover(
                limit=500, progress_callback=progress_callback
            )
            for r in results:
                if r.status == "READY":
                    counts["READY"] += 1
                else:
                    counts["FAILED"] += 1

            if progress_callback:
                progress_callback(
                    f"✅ [Giai đoạn: {stage_name}] Hoàn tất đồng bộ: {counts['READY']} thành công, {counts['FAILED']} thất bại"
                )
        except Exception as exc:  # noqa: BLE001
            if progress_callback:
                progress_callback(
                    f"⚠️ [Giai đoạn: {stage_name}] Lỗi trong quá trình đồng bộ tệp đính kèm: {_sanitize_error_message(exc)}"
                )

        if self._reconciliation_service is not None:
            try:
                cleaned = await self._reconciliation_service.reconcile_staging()
                if progress_callback and cleaned > 0:
                    progress_callback(
                        f"🧹 [Giai đoạn: {stage_name}] Đã dọn dẹp {cleaned} tệp tạm (staging)"
                    )
            except Exception as exc:  # noqa: BLE001
                if progress_callback:
                    progress_callback(
                        f"⚠️ [Giai đoạn: {stage_name}] Lỗi dọn dẹp tệp tạm: {_sanitize_error_message(exc)}"
                    )

        return counts

    async def run(
        self,
        config: CrawlConfig,
        existing_run_id: UUID | None = None,
        effective_config_override: dict[str, object] | None = None,
        progress_callback: Callable[[str], None] | None = None,
    ) -> RunSummary:
        """Execute finite crawl run sequence with retries, jitter, and completeness tracking."""
        cfg_dict = effective_config_override or config.to_dict()
        run_id = existing_run_id or await self._run_repo.start(
            command=config.mode,
            config=cfg_dict,
            installation_id=self._installation_id,
        )

        now = datetime.now(UTC)
        if progress_callback:
            progress_callback(
                f"🚀 Bắt đầu phiên cào [{config.mode}] (run_id: {str(run_id)[:8]}...)"
            )

        if hasattr(self._planning_repo, "plan_with_reasons"):
            res = await self._planning_repo.plan_with_reasons(config, now)
            if isinstance(res, tuple) and len(res) == 2:
                initial_items, unrouted = res
            else:
                initial_items, unrouted = res, []
        else:
            initial_items = await self._planning_repo.plan(config, now)
            unrouted = []

        if not initial_items:
            final_status = "WAITING_PROFILE" if unrouted else "SKIPPED"
            unrouted_reasons = tuple(u.reason for u in unrouted) if unrouted else ("NO_TARGETS",)
            if progress_callback:
                if unrouted:
                    progress_callback(
                        "⚠️ Targets require Facebook accounts not available on this worker (WAITING_PROFILE)"
                    )
                else:
                    progress_callback("ℹ️ Không có nhóm mục tiêu nào khả dụng (SKIPPED)")
            summary = RunSummary(
                run_id=run_id,
                runtime_status=final_status,
                completeness="NOT_REQUESTED",
                committed_counts={
                    "posts": 0,
                    "posts_updated": 0,
                    "comments": 0,
                    "comments_inserted": 0,
                    "comments_updated": 0,
                },
                attachment_counts={"READY": 0},
                stop_reasons=unrouted_reasons,
                exit_code=0,
                new_post_ids=(),
                updated_post_ids=(),
            )
            await self._run_repo.finish(run_id, final_status, summary)
            return summary

        new_post_ids: set[str] = set()
        updated_post_ids: set[str] = set()
        comment_stats = {"inserted": 0, "updated": 0}
        stop_reasons: list[str] = []
        completeness = "COMPLETE"
        total_attachment_counts = {"READY": 0}

        try:
            if config.mode == "comments":
                if progress_callback:
                    progress_callback("💬 Đang quét và làm mới bình luận (comments)...")
                _c_ins, _c_upd, comp, reasons = await self._execute_comment_refresh(
                    config,
                    run_id,
                    now,
                    progress_callback,
                    new_post_ids=new_post_ids,
                    updated_post_ids=updated_post_ids,
                    comment_stats=comment_stats,
                )
                completeness = combine_completeness(completeness, comp)
                stop_reasons.extend(reasons)
                c_comm = await self._sync_and_prune("comments", progress_callback)
                total_attachment_counts["READY"] += c_comm["READY"]
                if c_comm["FAILED"] > 0:
                    total_attachment_counts["FAILED"] = (
                        total_attachment_counts.get("FAILED", 0) + c_comm["FAILED"]
                    )
            elif config.mode == "run":
                # 3-stage sequence: discover -> activity -> due comment refresh
                if progress_callback:
                    progress_callback("▶️ Chuỗi tự động [1/3]: Khám phá bài viết mới (discover)...")
                disc_cfg = replace(config, mode="discover")
                _, comp1, r1 = await self._execute_feed_scan(
                    disc_cfg,
                    run_id,
                    now,
                    progress_callback,
                    new_post_ids=new_post_ids,
                    updated_post_ids=updated_post_ids,
                    comment_stats=comment_stats,
                )
                completeness = combine_completeness(completeness, comp1)
                stop_reasons.extend(r1)
                c1 = await self._sync_and_prune("discover", progress_callback)
                total_attachment_counts["READY"] += c1["READY"]
                if c1["FAILED"] > 0:
                    total_attachment_counts["FAILED"] = (
                        total_attachment_counts.get("FAILED", 0) + c1["FAILED"]
                    )

                if progress_callback:
                    progress_callback(
                        "▶️ Chuỗi tự động [2/3]: Quét hoạt động gần đây (activity)..."
                    )
                act_cfg = replace(config, mode="activity")
                _, comp2, r2 = await self._execute_feed_scan(
                    act_cfg,
                    run_id,
                    now,
                    progress_callback,
                    new_post_ids=new_post_ids,
                    updated_post_ids=updated_post_ids,
                    comment_stats=comment_stats,
                )
                completeness = combine_completeness(completeness, comp2)
                stop_reasons.extend(r2)
                c2 = await self._sync_and_prune("activity", progress_callback)
                total_attachment_counts["READY"] += c2["READY"]
                if c2["FAILED"] > 0:
                    total_attachment_counts["FAILED"] = (
                        total_attachment_counts.get("FAILED", 0) + c2["FAILED"]
                    )

                if progress_callback:
                    progress_callback("▶️ Chuỗi tự động [3/3]: Làm mới bình luận (comments)...")
                comm_cfg = replace(config, mode="comments")
                _c_ins, _c_upd, comp3, r3 = await self._execute_comment_refresh(
                    comm_cfg,
                    run_id,
                    now,
                    progress_callback,
                    new_post_ids=new_post_ids,
                    updated_post_ids=updated_post_ids,
                    comment_stats=comment_stats,
                )
                completeness = combine_completeness(completeness, comp3)
                stop_reasons.extend(r3)
                c3 = await self._sync_and_prune("comments", progress_callback)
                total_attachment_counts["READY"] += c3["READY"]
                if c3["FAILED"] > 0:
                    total_attachment_counts["FAILED"] = (
                        total_attachment_counts.get("FAILED", 0) + c3["FAILED"]
                    )
            else:
                if progress_callback:
                    progress_callback(f"▶️ Bắt đầu quét feed [{config.mode}]...")
                _, comp_s, r_s = await self._execute_feed_scan(
                    config,
                    run_id,
                    now,
                    progress_callback,
                    new_post_ids=new_post_ids,
                    updated_post_ids=updated_post_ids,
                    comment_stats=comment_stats,
                )
                completeness = combine_completeness(completeness, comp_s)
                stop_reasons.extend(r_s)
                c_s = await self._sync_and_prune(config.mode, progress_callback)
                total_attachment_counts["READY"] += c_s["READY"]
                if c_s["FAILED"] > 0:
                    total_attachment_counts["FAILED"] = (
                        total_attachment_counts.get("FAILED", 0) + c_s["FAILED"]
                    )

            final_status = "PARTIAL" if completeness in ("PARTIAL", "UNVERIFIED") else "COMPLETED"
            exit_code = 3 if completeness in ("PARTIAL", "UNVERIFIED") else 0
            summary = RunSummary(
                run_id=run_id,
                runtime_status=final_status,
                completeness=completeness,
                committed_counts={
                    "posts": len(new_post_ids),
                    "posts_updated": len(updated_post_ids),
                    "comments": comment_stats["inserted"] + comment_stats["updated"],
                    "comments_inserted": comment_stats["inserted"],
                    "comments_updated": comment_stats["updated"],
                },
                attachment_counts=total_attachment_counts,
                stop_reasons=tuple(stop_reasons) or ("END_OF_FEED",),
                exit_code=exit_code,
                new_post_ids=tuple(sorted(new_post_ids)),
                updated_post_ids=tuple(sorted(updated_post_ids)),
            )
            await self._run_repo.finish(run_id, final_status, summary)
            return summary
        except Exception as exc:  # noqa: BLE001
            # Preserve accumulated work in counts even on failure
            summary = RunSummary(
                run_id=run_id,
                runtime_status="FAILED",
                completeness="FAILED",
                committed_counts={
                    "posts": len(new_post_ids),
                    "posts_updated": len(updated_post_ids),
                    "comments": comment_stats["inserted"] + comment_stats["updated"],
                    "comments_inserted": comment_stats["inserted"],
                    "comments_updated": comment_stats["updated"],
                },
                attachment_counts={"READY": 0},
                stop_reasons=(str(exc),),
                exit_code=1,
                new_post_ids=tuple(sorted(new_post_ids)),
                updated_post_ids=tuple(sorted(updated_post_ids)),
            )
            await self._run_repo.finish(run_id, "FAILED", summary)
            return summary

    async def _execute_comment_refresh(
        self,
        config: CrawlConfig,
        run_id: UUID,
        now: datetime,
        progress_callback: Callable[[str], None] | None = None,
        new_post_ids: set[str] | None = None,
        updated_post_ids: set[str] | None = None,
        comment_stats: dict[str, int] | None = None,
    ) -> tuple[int, int, str, list[str]]:
        work_items = await self._planning_repo.plan(config, now)
        if not work_items:
            return 0, 0, "NOT_REQUESTED", ["NO_TARGETS_OR_ROUTING"]

        comments_inserted = 0
        comments_updated = 0
        stop_reasons: list[str] = []
        completeness = "COMPLETE"
        due_posts_found = False

        for item in work_items:
            due_posts = await self._planning_repo.get_due_comment_posts(
                item.group_id, config.max_refresh_posts, now
            )
            if not due_posts:
                continue
            due_posts_found = True

            profile = await self._local_repo.get_profile(item.profile_id)
            profile_name = getattr(profile, "name", str(item.profile_id))
            if progress_callback:
                group_ref = item.external_group_id or str(item.group_id)
                progress_callback(
                    f"📂 Đang mở profile [{profile_name}] cho nhóm [{group_ref}] [comments]..."
                )

            attempt_id = await self._run_repo.attempt(run_id, item, 1)
            ref = await self._browser.open(profile, headed=config.headed)
            try:
                for post_id, _ext_post_id, permalink, interval, failures in due_posts:

                    async def _on_snapshot(
                        draft: PostDraft,
                        obs: Observation,
                        cur_attempt_id: UUID = attempt_id,
                        cur_group_id: UUID = item.group_id,
                    ) -> None:
                        nonlocal comments_inserted, comments_updated
                        res = await self._content_repo.ingest_post(
                            attempt_id=cur_attempt_id,
                            group_id=cur_group_id,
                            draft=draft,
                            observation=obs,
                            storage_id=self._storage_id,
                        )
                        comments_inserted += res.comments_inserted
                        comments_updated += res.comments_updated
                        if comment_stats is not None:
                            comment_stats["inserted"] += res.comments_inserted
                            comment_stats["updated"] += res.comments_updated
                        if new_post_ids is not None and updated_post_ids is not None:
                            post_uuid_str = str(res.post_id)
                            if res.inserted:
                                new_post_ids.add(post_uuid_str)
                                updated_post_ids.discard(post_uuid_str)
                            elif res.updated and post_uuid_str not in new_post_ids:
                                updated_post_ids.add(post_uuid_str)

                        if res.version_ids and self._transfer_service is not None:
                            for ver_id in res.version_ids:
                                try:
                                    t = asyncio.create_task(
                                        self._transfer_service.transfer_one(ver_id)
                                    )
                                    self._pending_transfer_tasks.add(t)
                                    t.add_done_callback(self._pending_transfer_tasks.discard)
                                except Exception as exc:  # noqa: BLE001
                                    if progress_callback:
                                        progress_callback(
                                            f"⚠️ Không thể khởi tạo tải file đính kèm [{str(ver_id)[:8]}]: {_sanitize_error_message(exc)}"
                                        )

                        added = res.comments_inserted + res.comments_updated
                        if progress_callback and added > 0:
                            total_comms = comments_inserted + comments_updated
                            progress_callback(
                                f"💬 Đã cập nhật bình luận (+{added}) | Tổng comments: {total_comms}"
                            )

                    outcome = await self._browser.refresh_comments(
                        ref, permalink, config, _on_snapshot
                    )
                    obs = getattr(outcome, "observation", None)
                    raw_content = getattr(obs, "content_outcome", "COMPLETE")
                    raw_comments = getattr(obs, "comments_outcome", None)
                    c_out = raw_comments if raw_comments else raw_content
                    if isinstance(c_out, str):
                        completeness = combine_completeness(completeness, c_out)

                    evidence = getattr(obs, "evidence", {})
                    changed = (
                        bool(evidence.get("changed", True)) if isinstance(evidence, dict) else True
                    )
                    prev_int = interval if isinstance(interval, int) else None
                    fail_cnt = failures if isinstance(failures, int) else 0

                    decision = refresh_due(
                        outcome=c_out if isinstance(c_out, str) else "COMPLETE",
                        changed=changed,
                        previous_minutes=prev_int,
                        failure_count=fail_cnt,
                        now=now,
                    )
                    await self._planning_repo.update_post_refresh_decision(
                        post_id, c_out if isinstance(c_out, str) else "COMPLETE", decision, now
                    )
                    stop_reasons.append(
                        (obs.stop_reason if obs and isinstance(obs.stop_reason, str) else None)
                        or "COMMENT_REFRESH_COMPLETE"
                    )
                await self._run_repo.finish_attempt(
                    attempt_id,
                    "COMPLETED",
                    {"comments_persisted": comments_inserted + comments_updated},
                )
            finally:
                await self._browser.close(ref)

        if work_items and not due_posts_found:
            stop_reasons.append("ZERO_DUE_POSTS")
            completeness = combine_completeness(completeness, "PARTIAL")

        return comments_inserted, comments_updated, completeness, stop_reasons

    async def _execute_feed_scan(
        self,
        config: CrawlConfig,
        run_id: UUID,
        now: datetime,
        progress_callback: Callable[[str], None] | None = None,
        new_post_ids: set[str] | None = None,
        updated_post_ids: set[str] | None = None,
        comment_stats: dict[str, int] | None = None,
    ) -> tuple[int, str, list[str]]:
        if new_post_ids is None:
            new_post_ids = set()
        if updated_post_ids is None:
            updated_post_ids = set()

        work_items = await self._planning_repo.plan(config, now)
        if not work_items:
            return 0, "NOT_REQUESTED", ["NO_TARGETS_OR_ROUTING"]

        stop_reasons_list: list[str] = []
        posts_seen_total = 0
        completeness = "COMPLETE"

        async def _execute_work(item: WorkItem) -> None:
            nonlocal posts_seen_total, completeness
            lock = self._profile_locks.setdefault(item.profile_id, asyncio.Lock())
            async with lock, self._semaphore:
                attempt_id = await self._run_repo.attempt(run_id, item, 1)

                max_attempts = max(1, config.retries + 1)
                last_exc: Exception | None = None

                for attempt_num in range(1, max_attempts + 1):
                    try:
                        profile = await self._local_repo.get_profile(item.profile_id)
                        profile_name = getattr(profile, "name", str(item.profile_id))
                        if progress_callback:
                            group_ref = item.external_group_id or str(item.group_id)
                            stage_str = f" [{config.mode}]" if config.mode else ""
                            progress_callback(
                                f"📂 Đang mở profile [{profile_name}] cho nhóm [{group_ref}]{stage_str}..."
                            )

                        ref = await self._browser.open(profile, headed=config.headed)
                        try:

                            async def _on_post(
                                draft: PostDraft,
                                obs: Observation,
                                cur_attempt_id: UUID = attempt_id,
                            ) -> None:
                                nonlocal completeness
                                res = await self._content_repo.ingest_post(
                                    attempt_id=cur_attempt_id,
                                    group_id=item.group_id,
                                    draft=draft,
                                    observation=obs,
                                    storage_id=self._storage_id,
                                )
                                post_uuid_str = str(res.post_id)
                                if res.inserted:
                                    new_post_ids.add(post_uuid_str)
                                    updated_post_ids.discard(post_uuid_str)
                                elif res.updated and post_uuid_str not in new_post_ids:
                                    updated_post_ids.add(post_uuid_str)

                                if res.version_ids and self._transfer_service is not None:
                                    for ver_id in res.version_ids:
                                        try:
                                            t = asyncio.create_task(
                                                self._transfer_service.transfer_one(ver_id)
                                            )
                                            self._pending_transfer_tasks.add(t)
                                            t.add_done_callback(
                                                self._pending_transfer_tasks.discard
                                            )
                                        except Exception as exc:  # noqa: BLE001
                                            if progress_callback:
                                                progress_callback(
                                                    f"⚠️ Không thể khởi tạo tải file đính kèm [{str(ver_id)[:8]}]: {_sanitize_error_message(exc)}"
                                                )

                                if comment_stats is not None:
                                    comment_stats["inserted"] += res.comments_inserted
                                    comment_stats["updated"] += res.comments_updated

                                if progress_callback:
                                    ext_id = draft.external_id or post_uuid_str[:8]
                                    snippet = _format_post_snippet(draft.content, max_words=12)
                                    pub_time = (
                                        draft.published_at.isoformat()
                                        if draft.published_at
                                        else (draft.published_at_raw or "unknown")
                                    )
                                    classification = (
                                        "new"
                                        if res.inserted
                                        else ("updated" if res.updated else "seen")
                                    )
                                    progress_callback(
                                        f"📄 Đã lưu bài viết [{ext_id}]: {snippet} (phát hành: {pub_time}, phân loại: {classification})"
                                    )

                                if obs.content_outcome in ("PARTIAL", "UNVERIFIED", "FAILED"):
                                    completeness = combine_completeness(
                                        completeness, obs.content_outcome
                                    )

                            group_url = item.canonical_url or (
                                f"https://www.facebook.com/groups/{item.external_group_id}/"
                                if item.external_group_id
                                else None
                            )
                            outcome = await asyncio.wait_for(
                                self._browser.scan_feed(
                                    ref,
                                    config,
                                    _on_post,
                                    url=group_url,
                                    progress_callback=progress_callback,
                                ),
                                timeout=float(config.timeout_seconds),
                            )
                            seen = getattr(outcome, "posts_seen", 0)
                            if isinstance(seen, int):
                                posts_seen_total += seen
                            obs = getattr(outcome, "observation", None)
                            if obs is not None:
                                c_out = getattr(obs, "content_outcome", None)
                                if c_out and isinstance(c_out, str):
                                    completeness = combine_completeness(completeness, c_out)
                            stop_reasons_list.append(
                                (obs.stop_reason if obs and obs.stop_reason else None)
                                or getattr(outcome, "stop_reason", None)
                                or "END_OF_FEED"
                            )
                            await self._run_repo.finish_attempt(
                                attempt_id,
                                "COMPLETED",
                                {"posts_persisted": len(new_post_ids)},
                            )
                            break
                        finally:
                            await self._browser.close(ref)
                    except Exception as exc:  # noqa: BLE001
                        last_exc = exc
                        if attempt_num < max_attempts:
                            if progress_callback:
                                sanitized = _sanitize_error_message(exc)
                                progress_callback(
                                    f"⚠️ Lần thử [{attempt_num}/{max_attempts}] thất bại ({sanitized}), đang thử lại..."
                                )
                            jitter = random.uniform(0.5, 1.5)
                            await asyncio.sleep(2 * attempt_num * jitter)
                        else:
                            await self._run_repo.finish_attempt(
                                attempt_id, "FAILED", {"error": str(exc)}
                            )
                            raise last_exc

        tasks = [asyncio.create_task(_execute_work(item)) for item in work_items]
        if tasks:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            first_exc: BaseException | None = None
            for d in done:
                exc = d.exception()
                if exc is not None and first_exc is None:
                    first_exc = exc

            if first_exc is not None:
                for p in pending:
                    p.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                raise first_exc

        if (
            work_items
            and len(new_post_ids) == 0
            and len(updated_post_ids) == 0
            and posts_seen_total == 0
            and completeness == "COMPLETE"
        ):
            completeness = "PARTIAL"
            stop_reasons_list.append("ZERO_POSTS_EXTRACTED")
        return len(new_post_ids), completeness, stop_reasons_list
