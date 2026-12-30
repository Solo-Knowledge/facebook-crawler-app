"""Request and response bodies. Error bodies are always `ErrorBody`."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator


class ErrorBody(BaseModel):
    code: str
    message: str


class ApiError(Exception):
    """An error the caller is told about, with a Vietnamese message that quotes no content."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


# -- operations ---------------------------------------------------------------------------


class OperationStatus(str, Enum):
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class JoinedGroup(BaseModel):
    external_id: str
    name: str | None = None
    url: str = ""


class ImportedOut(BaseModel):
    file: str
    ok: bool
    message: str


class Operation(BaseModel):
    id: UUID
    kind: str
    session_id: UUID | None
    status: OperationStatus
    message: str
    joined: list[JoinedGroup] | None = None
    complete: bool | None = None
    imports: list[ImportedOut] | None = None


# -- sessions -----------------------------------------------------------------------------


class SetupOut(BaseModel):
    browser: bool
    session: bool
    group: bool
    run: bool
    task: bool | None  # the Windows task is installed; None where there is no such task


class SessionOut(BaseModel):
    id: UUID
    name: str
    account_id: str
    status: str
    checked_at: datetime | None
    group_count: int
    paused: bool
    busy: bool


class CookieFile(BaseModel):
    name: str = Field(max_length=500)
    content: str = Field(max_length=1_000_000)

    @field_validator("content")
    @classmethod
    def _at_most_one_megabyte(cls, value: str) -> str:
        if len(value.encode()) > 1_000_000:
            raise ValueError("too large")
        return value


class ImportCookiesBody(BaseModel):
    files: list[CookieFile] = Field(min_length=1, max_length=50)


class LoginBody(BaseModel):
    session_id: UUID | None = None


# -- limits and profiles ---------------------------------------------------------------------


class LimitsBody(BaseModel):
    max_posts: int = Field(ge=1)
    max_scrolls: int = Field(ge=1)
    max_comments_per_post: int = Field(ge=1)
    comment_posts: int = Field(ge=0)
    step_seconds: int = Field(ge=1)


class ProfileBody(BaseModel):
    name: str
    limits: LimitsBody


class ProfileOut(BaseModel):
    id: UUID
    name: str
    limits: LimitsBody
    is_default: bool
    group_count: int


# -- groups -------------------------------------------------------------------------------


class GroupOut(BaseModel):
    id: UUID
    external_id: str
    name: str
    url: str
    session_id: UUID | None
    session_name: str | None
    enabled: bool
    profile_id: UUID | None
    profile_name: str  # the profile the group follows, the default one when none was chosen
    own_limits: LimitsBody | None
    mark: datetime | None
    post_count: int
    state: str | None  # RUNNING | WAITING | None


class AddGroupsBody(BaseModel):
    session_id: UUID
    urls: list[str] = Field(default_factory=list)
    joined: list[JoinedGroup] = Field(default_factory=list)


class AddedOut(BaseModel):
    added: int


class AssignBody(BaseModel):
    group_ids: list[UUID]
    session_id: UUID


class ConfigBody(BaseModel):
    group_ids: list[UUID]
    profile_id: UUID | None = None
    limits: LimitsBody | None = None


class RemoveBody(BaseModel):
    group_ids: list[UUID]


class EnabledBody(BaseModel):
    group_ids: list[UUID]
    enabled: bool


class PausedBody(BaseModel):
    paused: bool


# -- runs and the queue -------------------------------------------------------------------


class RunBody(BaseModel):
    group_ids: list[UUID] = Field(min_length=1)


class StepOut(BaseModel):
    kind: str
    result: str | None
    label: str
    reason: str
    reason_text: str
    counts: dict[str, int]


class RunOut(BaseModel):
    id: UUID
    target_id: UUID
    group_name: str
    session_name: str
    started_at: datetime
    finished_at: datetime | None
    steps: list[StepOut]


class PostOut(BaseModel):
    id: UUID
    permalink: str
    author: str | None
    content: str | None
    published_at: datetime | None
    published_at_raw: str | None
    change: str
    comment_count: int
    media_count: int
    truncated: bool


class CommentOut(BaseModel):
    id: UUID
    parent_id: UUID | None
    author: str | None
    content: str | None
    published_at: datetime | None
    published_at_raw: str | None


class PostDetailOut(BaseModel):
    post: PostOut
    comments: list[CommentOut]


class ProgressOut(BaseModel):
    step: str
    posts_seen: int
    posts_limit: int
    new: int
    changed: int
    unchanged: int
    comment_posts_done: int
    comment_posts_total: int
    comments: int


class RunningBaseOut(BaseModel):
    target_id: UUID
    group_name: str
    run_id: UUID | None
    started_at: datetime
    progress: ProgressOut | None
    stopping: bool


class RunningOut(RunningBaseOut):
    session_name: str


class QueueWaitingOut(BaseModel):
    target_id: UUID
    group_name: str


class ProblemOut(BaseModel):
    code: str
    message: str


class QueueOut(BaseModel):
    running: list[RunningOut]
    waiting: list[QueueWaitingOut]
    paused: bool
    problem: ProblemOut | None
    worker_seen: bool  # the worker was seen in the last 30 seconds


class StopBody(BaseModel):
    all: bool = False  # stop everything and clear the waiting
    target_id: UUID | None = None  # stop this group only


class PauseBody(BaseModel):
    paused: bool


class TaskOut(BaseModel):
    state: str  # a TaskState
    last_wake_at: datetime | None  # when Windows last woke the worker


# -- system -------------------------------------------------------------------------------


class SystemUpdate(BaseModel):
    browser_path: str | None
    headed_crawl: bool
    log_days: int | None = Field(default=None, ge=1, le=3650)
    max_browsers: int | None = Field(default=None, ge=1, le=10)


class SystemOut(BaseModel):
    browser_path: str | None
    headed_crawl: bool
    log_days: int
    max_browsers: int
    data_dir: str
    database_kind: str
    database_path: str | None
    next_database_path: str | None  # where the data moves at the next start
    database_problem: str | None  # why the last planned move did not happen


class DatabaseMoveBody(BaseModel):
    folder: str = Field(min_length=1, max_length=1000)
    use_existing: bool = False


class DiskOut(BaseModel):
    free_bytes: int
    total_bytes: int
    used_bytes: int


class BrowserOut(BaseModel):
    name: str
    path: str
    version: str | None


class BrowsersOut(BaseModel):
    supported_version: str
    browsers: list[BrowserOut]


class BrowserTestBody(BaseModel):
    # Stripped like the saved path, so that setup sees the same path in both.
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


# -- reports ------------------------------------------------------------------------------


class PostCountsOut(BaseModel):
    new: int
    changed: int
    unchanged: int
    total: int
    comments_new: int | None  # null where comments cannot be told apart


class DayRowOut(BaseModel):
    day: date
    counts: PostCountsOut


class GroupRowOut(BaseModel):
    target_id: UUID
    name: str
    removed: bool
    counts: PostCountsOut


class SessionRowOut(BaseModel):
    session_id: UUID
    name: str
    group_count: int
    counts: PostCountsOut


class RunFiguresOut(BaseModel):
    runs: int
    feed: dict[str, int]
    comments: dict[str, int]
    average_seconds: int | None
    top_reason: str | None
    top_reason_text: str | None


class ReportOut(BaseModel):
    days: list[DayRowOut]
    groups: list[GroupRowOut]
    sessions: list[SessionRowOut]
    figures: RunFiguresOut
    previous: RunFiguresOut
    late_runs: int | None = None  # not measured yet
    files_new: int | None = None  # files are not stored yet


class AttentionOut(BaseModel):
    code: str
    subject: str
    detail: str
    target_id: UUID | None


class OverviewOut(BaseModel):
    attention: list[AttentionOut]
    today: PostCountsOut
    week: list[DayRowOut]  # seven days, the last one today


class ReportGroupOption(BaseModel):
    id: UUID
    name: str
    removed: bool


class ReportSessionOption(BaseModel):
    id: UUID
    name: str


class ReportOptionsOut(BaseModel):
    groups: list[ReportGroupOption]
    sessions: list[ReportSessionOption]
