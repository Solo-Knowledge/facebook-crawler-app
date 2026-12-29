"""Bootstrap module managing runtime lifecycle and service factories."""

from __future__ import annotations

import signal
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.adapters.database.engines import open_local, open_server
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.server.repositories import (
    ContentRepository,
    FileCatalog,
    PlanningRepository,
    RunRepository,
    TargetRepository,
)
from fbcli.adapters.database.server.stateless_repositories import (
    AccessGrantRepository,
    AccountRepository,
    WorkerProfileRepository,
    WorkerRepository,
)
from fbcli.adapters.runtime.cancellation import CancellationToken
from fbcli.adapters.runtime.io import BoundedIO
from fbcli.adapters.runtime.locks import LockManager
from fbcli.adapters.runtime.processes import ProcessManager
from fbcli.adapters.storage.download import HttpSourceDownloader
from fbcli.adapters.storage.minio import MinioObjectStore
from fbcli.adapters.storage.staging import LocalStagingManager
from fbcli.application.crawling import CrawlService
from fbcli.application.groups import GroupService, TargetService
from fbcli.application.profiles import ProfileService
from fbcli.application.reconciliation import ReconciliationService
from fbcli.application.runs import RunService
from fbcli.application.transfers import FileService, TransferService
from fbcli.config.paths import Paths
from fbcli.config.settings import Settings


@dataclass
class Runtime:
    """Runtime container holding active process lifecycle resources."""

    settings: Settings
    paths: Paths
    io: BoundedIO
    locks: LockManager
    cancellation: CancellationToken
    processes: ProcessManager
    capabilities: frozenset[str]
    browser: BrowserRuntime | None = None
    local_repo: LocalRepository | None = None
    target_repo: TargetRepository | None = None
    planning_repo: PlanningRepository | None = None
    run_repo: RunRepository | None = None
    content_repo: ContentRepository | None = None

    def lock(self, kind: str, key: str) -> AbstractAsyncContextManager[None]:
        """Acquire hierarchical advisory lock."""
        return self.locks.lock(kind, key)

    def check_active(self) -> None:
        """Check if execution is active, raising if cancelled."""
        self.cancellation.check_active()

    def request_cancel(self) -> None:
        """Signal cooperative cancellation to runtime."""
        self.cancellation.request_cancel()

    def get_profile_service(self) -> ProfileService:
        """Create ProfileService wired to runtime ports."""
        if self.local_repo is None:
            session_factory = open_local(self.paths)
            self.local_repo = LocalRepository(session_factory)
        if self.browser is None:
            self.browser = BrowserRuntime(self.paths)

        account_repo: AccountRepository | None = None
        worker_profile_repo: WorkerProfileRepository | None = None
        worker_repo: WorkerRepository | None = None
        worker_id: UUID | None = None
        if self.settings.database_url:
            from fbcli.adapters.database.local.fs_profiles import LocalProfileManager

            server_factory = open_server(self.settings.database_url)
            account_repo = AccountRepository(server_factory)
            worker_profile_repo = WorkerProfileRepository(server_factory)
            worker_repo = WorkerRepository(server_factory)
            try:
                fs_mgr = LocalProfileManager(self.paths)
                worker_id = UUID(fs_mgr.get_device_id())
            except Exception:  # noqa: BLE001
                worker_id = None

        return ProfileService(
            local=self.local_repo,
            browser=self.browser,
            runtime=self,
            paths_base=self.paths.profiles,
            account_repo=account_repo,
            worker_profile_repo=worker_profile_repo,
            worker_repo=worker_repo,
            worker_id=worker_id,
        )

    def get_group_service(self) -> GroupService:
        """Create GroupService wired to runtime ports."""
        if self.local_repo is None:
            session_factory = open_local(self.paths)
            self.local_repo = LocalRepository(session_factory)
        if self.browser is None:
            self.browser = BrowserRuntime(self.paths)

        grant_repo: AccessGrantRepository | None = None
        account_repo: AccountRepository | None = None
        server_factory = None
        if self.settings.database_url:
            server_factory = open_server(self.settings.database_url)
            grant_repo = AccessGrantRepository(server_factory)
            account_repo = AccountRepository(server_factory)

        return GroupService(
            local=self.local_repo,
            browser=self.browser,
            runtime=self,
            session_factory=server_factory,
            grant_repo=grant_repo,
            account_repo=account_repo,
        )

    def get_target_service(self) -> TargetService:
        """Create TargetService wired to runtime ports."""
        if self.local_repo is None:
            session_factory = open_local(self.paths)
            self.local_repo = LocalRepository(session_factory)

        grant_repo: AccessGrantRepository | None = None
        account_repo: AccountRepository | None = None
        server_factory = None
        if self.target_repo is None and self.settings.database_url:
            server_factory = open_server(self.settings.database_url)
            self.target_repo = TargetRepository(server_factory)
            grant_repo = AccessGrantRepository(server_factory)
            account_repo = AccountRepository(server_factory)
        elif self.settings.database_url:
            server_factory = open_server(self.settings.database_url)
            grant_repo = AccessGrantRepository(server_factory)
            account_repo = AccountRepository(server_factory)

        return TargetService(
            local=self.local_repo,
            target_repo=self.target_repo,
            grant_repo=grant_repo,
            account_repo=account_repo,
            session_factory=server_factory,
        )

    def get_local_repo(self) -> LocalRepository:
        """Get or initialize LocalRepository."""
        if self.local_repo is None:
            self.local_repo = LocalRepository(open_local(self.paths))
        return self.local_repo

    def get_planning_repo(self) -> PlanningRepository:
        """Get or initialize PlanningRepository."""
        local_repo = self.get_local_repo()
        if self.planning_repo is None:
            server_factory = open_server(self.settings.database_url or "")
            self.planning_repo = PlanningRepository(server_factory, local_repo)
        return self.planning_repo

    def get_run_repo(self) -> RunRepository:
        """Get or initialize RunRepository."""
        if self.run_repo is None:
            server_factory = open_server(self.settings.database_url or "")
            self.run_repo = RunRepository(server_factory)
        return self.run_repo

    def get_content_repo(self) -> ContentRepository:
        """Get or initialize ContentRepository."""
        if self.content_repo is None:
            server_factory = open_server(self.settings.database_url or "")
            self.content_repo = ContentRepository(server_factory)
        return self.content_repo

    def get_crawl_service(self) -> CrawlService:
        """Create CrawlService wired to runtime ports."""
        if self.browser is None:
            self.browser = BrowserRuntime(self.paths)
        local_repo = self.get_local_repo()
        planning_repo = self.get_planning_repo()
        run_repo = self.get_run_repo()
        content_repo = self.get_content_repo()
        storage_id: UUID | None = None
        transfer_svc: TransferService | None = None
        recon_svc: ReconciliationService | None = None
        if self.settings.minio_endpoint and self.settings.database_url:
            from fbcli.adapters.database.identity import resolve_storage

            server_factory = open_server(self.settings.database_url)
            try:
                storage_loc = resolve_storage(server_factory, self.settings)
                storage_id = storage_loc.id
                transfer_svc = self.get_transfer_service(storage_id, storage_loc.bucket)
                recon_svc = self.get_reconciliation_service(storage_id, storage_loc.bucket)
            except Exception:  # noqa: BLE001
                storage_id = None
                transfer_svc = None
                recon_svc = None
        return CrawlService(
            planning_repo=planning_repo,
            run_repo=run_repo,
            content_repo=content_repo,
            local_repo=local_repo,
            browser=self.browser,
            storage_id=storage_id,
            installation_id="fbcli_install",
            transfer_service=transfer_svc,
            reconciliation_service=recon_svc,
        )

    def get_run_service(self) -> RunService:
        """Create RunService wired to runtime ports."""
        local_repo = self.get_local_repo()
        run_repo = self.get_run_repo()
        return RunService(
            run_repo=run_repo,
            crawl_service=self.get_crawl_service(),
            local_repo=local_repo,
            process_manager=self.processes,
        )

    def get_file_catalog(self) -> FileCatalog:
        """Get or initialize FileCatalog."""
        server_factory = open_server(self.settings.database_url or "")
        return FileCatalog(server_factory)

    def get_minio_store(self, storage_id: UUID, bucket: str) -> MinioObjectStore:
        """Create MinioObjectStore adapter."""
        from minio import Minio

        endpoint = self.settings.minio_endpoint or "127.0.0.1:9000"
        clean_endpoint = endpoint.replace("http://", "").replace("https://", "")
        client = Minio(
            endpoint=clean_endpoint,
            access_key=self.settings.minio_access_key or "fbcli",
            secret_key=self.settings.minio_secret_key or "fbcli_secret",
            secure=self.settings.minio_secure,
        )
        return MinioObjectStore(
            client=client,
            bucket=bucket,
            storage_id=storage_id,
            io=self.io,
            object_prefix=self.settings.minio_prefix,
        )

    def get_transfer_service(self, storage_id: UUID, bucket: str) -> TransferService:
        """Create TransferService wired to runtime ports."""
        catalog = self.get_file_catalog()
        store = self.get_minio_store(storage_id, bucket)
        staging = self.get_staging(uuid4())
        downloader = self.get_downloader()
        return TransferService(
            catalog=catalog,
            store=store,
            staging=staging,
            downloader=downloader,
            runtime=self,
            storage_location_id=storage_id,
            object_prefix=self.settings.minio_prefix,
        )

    def get_file_service(self, storage_id: UUID, bucket: str) -> FileService:
        """Create FileService wired to runtime ports."""
        catalog = self.get_file_catalog()
        store = self.get_minio_store(storage_id, bucket)
        transfer_svc = self.get_transfer_service(storage_id, bucket)
        return FileService(catalog=catalog, store=store, transfer_service=transfer_svc)

    def get_reconciliation_service(self, storage_id: UUID, bucket: str) -> ReconciliationService:
        """Create ReconciliationService wired to runtime ports."""
        catalog = self.get_file_catalog()
        store = self.get_minio_store(storage_id, bucket)
        staging = self.get_staging(uuid4())
        return ReconciliationService(
            catalog=catalog,
            store=store,
            staging=staging,
            staging_root=self.paths.staging,
        )

    def get_downloader(self) -> HttpSourceDownloader:
        """Create configured HttpSourceDownloader adapter."""
        if self.browser is None:
            self.browser = BrowserRuntime(self.paths)
        return HttpSourceDownloader(browser=self.browser, runtime=self)

    def get_staging(self, database_id: UUID) -> LocalStagingManager:
        """Create LocalStagingManager bound to database ID and staging root."""
        session_factory = open_local(self.paths)
        return LocalStagingManager(
            database_id=database_id,
            staging_root=self.paths.staging,
            session_factory=session_factory,
        )


@asynccontextmanager
async def build_runtime(
    settings: Settings,
    paths: Paths,
    capabilities: frozenset[str] | None = None,
) -> AsyncGenerator[Runtime, None]:
    """Build and lifecycle-manage the execution runtime with bounded I/O."""
    caps = capabilities or frozenset()
    io = BoundedIO(workers=4, max_inflight=4)
    locks = LockManager(paths)
    cancellation = CancellationToken()
    processes = ProcessManager()

    # Register cooperative cancellation signal handlers if feasible
    original_sigint = None
    original_sigterm = None
    try:

        def _handle_cancel_signal(signum: int, frame: object) -> None:
            cancellation.request_cancel()

        original_sigint = signal.signal(signal.SIGINT, _handle_cancel_signal)
        if hasattr(signal, "SIGTERM"):
            original_sigterm = signal.signal(signal.SIGTERM, _handle_cancel_signal)
    except (ValueError, AttributeError):
        # Can occur in non-main threads or restricted environments
        pass

    browser = (
        BrowserRuntime(paths)
        if ("browser" in caps or "profile" in caps or "crawl" in caps)
        else None
    )
    local_repo = (
        LocalRepository(open_local(paths))
        if ("local_db" in caps or "profile" in caps or "crawl" in caps or "run" in caps)
        else None
    )
    target_repo = (
        TargetRepository(open_server(settings.database_url))
        if (settings.database_url and ("server_db" in caps or "target" in caps or "crawl" in caps))
        else None
    )
    run_repo = (
        RunRepository(open_server(settings.database_url))
        if (settings.database_url and ("server_db" in caps or "crawl" in caps or "run" in caps))
        else None
    )
    content_repo = (
        ContentRepository(open_server(settings.database_url))
        if (settings.database_url and ("server_db" in caps or "crawl" in caps))
        else None
    )
    planning_repo = (
        PlanningRepository(open_server(settings.database_url), local_repo)
        if (settings.database_url and local_repo and ("server_db" in caps or "crawl" in caps))
        else None
    )

    runtime = Runtime(
        settings=settings,
        paths=paths,
        io=io,
        locks=locks,
        cancellation=cancellation,
        processes=processes,
        capabilities=caps,
        browser=browser,
        local_repo=local_repo,
        target_repo=target_repo,
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
    )

    try:
        yield runtime
    finally:
        # Restore signals
        if original_sigint is not None:
            try:
                signal.signal(signal.SIGINT, original_sigint)
            except (ValueError, AttributeError):
                pass
        if original_sigterm is not None:
            try:
                signal.signal(signal.SIGTERM, original_sigterm)
            except (ValueError, AttributeError):
                pass

        # Drain and shutdown bounded executor
        await io.close()
