"""Disposable-worker Python guards and fail-closed isolation preflight.

These are accidental-access safeguards, NOT a hostile-code security sandbox.
No verified OS network/filesystem sandbox adapter exists in this stage. Hard
isolation remains unavailable. Controlled Windows execution needs explicit intent
and a fresh, run-bound Python preflight for each evaluation worker.
Importing this module installs nothing; bootstrap() is worker-only and permanent.
"""

from __future__ import annotations

import argparse
import _socket
import dataclasses
import hashlib
import importlib.abc
from importlib.machinery import ModuleSpec
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from typing import Any, Callable


EVENT_PREFIX = "W7_INTEGRITY "
REPORT_PREFIX = "W7_REPORT "
BLOCKED_IMPORTS = (
    "openai", "tavily", "anthropic", "cohere", "google.genai",
    "google.generativeai", "langsmith", "langfuse", "opentelemetry", "wandb",
    "ctypes", "cffi", "src.main", "src.container",
)
_ACTIVE: WorkerIsolation | None = None
ACKNOWLEDGMENT = "I acknowledge that Python safeguards do not constitute a hard security sandbox."
LIMITATIONS = (
    "Python safeguards are not a hard security sandbox.",
    "OS network and filesystem restrictions are unverified.",
    "Integrity observations cover guarded Python operations, not arbitrary native code.",
)


class PolicyError(ValueError):
    """Explicit execution intent or its run-scoped verification is missing."""
    def __init__(self, message: str, *, report: dict[str, Any] | None = None):
        super().__init__(message)
        self.report = report


@dataclasses.dataclass(frozen=True)
class IsolationPolicy:
    profile: str = "hard"
    acknowledge_no_hard_sandbox: bool = False

    def __post_init__(self) -> None:
        if type(self.profile) is not str or self.profile not in {"hard", "controlled-offline"}:
            raise PolicyError("unknown isolation profile")
        if type(self.acknowledge_no_hard_sandbox) is not bool:
            raise PolicyError("acknowledgment must be explicit boolean intent")
        if self.profile == "controlled-offline" and not self.acknowledge_no_hard_sandbox:
            raise PolicyError("controlled-offline requires --acknowledge-no-hard-sandbox: " + ACKNOWLEDGMENT)
        if self.profile == "hard" and self.acknowledge_no_hard_sandbox:
            raise PolicyError("acknowledgment requires explicit controlled-offline selection")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def interpreter_identity() -> dict[str, str]:
    descriptor = {"executable": str(Path(sys.executable).resolve()), "version": sys.version,
                  "implementation": sys.implementation.name, "platform": sys.platform}
    if _ACTIVE is not None:
        # Hash before installing guards; do not broaden file access to the venv's
        # launcher just to reread it at every invoke/resume. OS immutability is
        # explicitly unverified. Runtime descriptor changes still fail closed.
        cached = _ACTIVE._interpreter_identity
        if descriptor != {k: v for k, v in cached.items() if k != "executable_sha256"}:
            raise PolicyError("worker interpreter descriptor changed")
        return dict(cached)
    return {**descriptor, "executable_sha256": hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()}


def harness_identity(repository: Path) -> dict[str, str]:
    names = ("evaluate_week7.py", "week7_isolation.py", "week7_runtime.py",
             "week7_workflow.py", "week7_specialized.py", "week7_scoring.py", "week7_runner.py")
    return {name: hashlib.sha256((repository / "scripts" / name).read_bytes()).hexdigest()
            for name in names}


@dataclasses.dataclass(frozen=True)
class ExecutionContext:
    """Explicit IPC payload for a single run/worker, not a security credential.

    The fresh supervisor factory accepts no saved report. Bootstrap independently
    checks identity and binding. Cooperative Python can forge data; this is not
    an OS sandbox or an authorization service for hostile code.
    """
    run_id: str
    worker_id: str
    repository: str
    report_json: str
    issued_at: float

    def to_wire(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_wire(cls, value: dict[str, Any]) -> ExecutionContext:
        if type(value) is not dict or set(value) != {f.name for f in dataclasses.fields(cls)}:
            raise PolicyError("malformed worker execution context")
        try:
            context = cls(**value)
            if (not all(type(x) is str and x for x in (context.run_id, context.worker_id,
                    context.repository, context.report_json)) or type(context.issued_at) not in (int, float)
                    or not 0 <= time.time() - context.issued_at <= 120):
                raise PolicyError("invalid or stale worker execution context")
            return context
        except (TypeError, ValueError) as error:
            raise PolicyError("invalid worker execution context") from error


def _verified_report(report: Any, repository: Path) -> None:
    if type(report) is not dict:
        raise PolicyError("malformed preflight report")
    body = {k: v for k, v in report.items() if k != "report_sha256"}
    if report.get("report_sha256") != _digest(body):
        raise PolicyError("preflight report hash mismatch")
    if (report.get("profile") != "controlled-offline" or report.get("acknowledgment") != ACKNOWLEDGMENT
            or report.get("python_safeguards_passed") is not True
            or report.get("eligible_for_controlled_execution") is not True
            or report.get("execution_authorized") is not False or report.get("diagnostic_only") is not False
            or report.get("scenarios_executed") != 0 or not _probes_pass(report.get("probes"))
            or report.get("limitations") != list(LIMITATIONS)
            or report.get("hard_isolation") != hard_isolation_status()):
        raise PolicyError("preflight does not establish controlled execution eligibility")
    if report.get("interpreter") != interpreter_identity():
        raise PolicyError("preflight interpreter mismatch")
    if report.get("harness") != harness_identity(repository):
        raise PolicyError("preflight harness mismatch")


def prepare_worker_context(repository: Path, policy: IsolationPolicy, *, run_id: str,
                           worker_id: str, request_sha256: str | None = None) -> ExecutionContext:
    """Future supervisor handoff only: always run fresh probes, never load a report.

    Does not launch an evaluation worker or execute any scenario.
    """
    if not isinstance(policy, IsolationPolicy):
        raise PolicyError("explicit isolation policy required")
    if policy.profile == "hard":
        require_hard_isolation()
    if not all(type(x) is str and x.strip() for x in (run_id, worker_id)):
        raise PolicyError("explicit run and worker identities required")
    code, report = preflight(repository, policy=policy)
    if code != 0:
        raise PolicyError("fresh Python isolation preflight failed", report=report)
    _verified_report(report, repository)
    # Standalone reports have no worker binding and cannot bootstrap execution.
    report.pop("report_sha256")
    report["worker_binding"] = {"run_id": run_id, "worker_id": worker_id,
                                "repository": str(repository.resolve())}
    if request_sha256 is not None:
        if (type(request_sha256) is not str or len(request_sha256) != 64
                or any(c not in "0123456789abcdef" for c in request_sha256)):
            raise PolicyError("invalid bound worker request hash")
        report["worker_binding"]["request_sha256"] = request_sha256
    report["report_sha256"] = _digest(report)
    return ExecutionContext(run_id, worker_id, str(repository.resolve()),
                            json.dumps(report, sort_keys=True), time.time())


def require_execution(context: ExecutionContext | None = None) -> None:
    """Default remains hard; a context cannot bless an unbootstrapped worker."""
    if context is None:
        require_hard_isolation()
    if not isinstance(context, ExecutionContext) or _ACTIVE is None:
        raise PolicyError("execution requires a bootstrapped worker and explicit context")
    if _ACTIVE.execution_context != context or _ACTIVE._closing:
        raise PolicyError("worker execution context mismatch or worker closed")
    _ACTIVE.ledger.require_clean()
    _verified_report(json.loads(context.report_json), _ACTIVE.repository)


class IsolationViolation(RuntimeError):
    """A guard refused an operation; the ledger retains it if callers catch it."""


class HardIsolationUnavailable(RuntimeError):
    """No independently verified OS containment provider is installed."""


class IntegrityLedger:
    """Independent of workflow state; emit each violation before raising.

    Snapshots are copies. Worker subprocess output is captured by the supervisor
    as a second copy, so catching an exception cannot clear the parent's evidence.
    This is integrity monitoring for cooperative Python, not tamper resistance.
    """

    def __init__(self, emit: Callable[[dict[str, Any]], None] | None = None) -> None:
        self._events: list[dict[str, Any]] = []
        self._emit = emit
        self._lock = threading.Lock()

    def record(self, category: str, operation: str, target: str = "") -> None:
        # Do not log credentials, environment values, HTTP bodies or commands.
        with self._lock:
            event = {"sequence": len(self._events) + 1, "category": category,
                     "operation": operation, "target": target}
            self._events.append(event)
            if self._emit is not None:
                self._emit(dict(event))

    def snapshot(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(dict(event) for event in self._events)

    def require_clean(self) -> None:
        if self.snapshot():
            raise IsolationViolation("worker integrity ledger contains violations")


def hard_isolation_status() -> dict[str, Any]:
    return {
        "verified": False,
        "network_restrictions_verified": False,
        "filesystem_restrictions_verified": False,
        "reason": "No independently verified OS sandbox provider is implemented; Python guards are not a hard sandbox.",
    }


def require_hard_isolation() -> None:
    """Future execution must call this gate; no CLI assertion can bypass it."""
    raise HardIsolationUnavailable(hard_isolation_status()["reason"])


def clean_environment(temporary_root: Path | None = None) -> dict[str, str]:
    """Allow-list environment names; never copy API credentials or tracing config."""
    result = {name: os.environ[name] for name in ("SystemRoot", "SYSTEMROOT", "WINDIR")
              if name in os.environ}
    result.update({
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_DOTENV_DISABLED": "1",
        "LANGCHAIN_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",
        "LANGSMITH_TRACING": "false", "OTEL_SDK_DISABLED": "true",
    })
    if temporary_root is not None:
        result.update(TEMP=str(temporary_root), TMP=str(temporary_root))
    return result


def _under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


class _ImportTripwire(importlib.abc.MetaPathFinder):
    def __init__(self, worker: WorkerIsolation) -> None:
        self.worker = worker

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> None:
        if any(fullname == name or fullname.startswith(name + ".") for name in BLOCKED_IMPORTS):
            self.worker.deny("initialization", "import", fullname)
        return None


class WorkerIsolation:
    """Use only in a fresh process. Audit hooks cannot safely be uninstalled."""

    def __init__(self, repository: Path, ledger: IntegrityLedger) -> None:
        self.repository = repository.resolve()
        self.ledger = ledger
        self._temporary: tempfile.TemporaryDirectory[str] | None = None
        self.root: Path | None = None
        self._databases: set[Path] = set()
        self._read_roots: tuple[Path, ...] = ()
        self._connect = sqlite3.connect
        self._initial_cwd = Path.cwd().resolve()
        self._closing = False
        self._interpreter_identity = interpreter_identity()
        self.execution_context: ExecutionContext | None = None

    def deny(self, category: str, operation: str, target: str = "") -> None:
        self.ledger.record(category, operation, target)
        raise IsolationViolation(f"{category}: blocked {operation}" + (f" ({target})" if target else ""))

    def policy_metadata(self) -> dict[str, Any]:
        """Export selected scope and actual violations, not invented activity counts."""
        if self.execution_context is None:
            raise PolicyError("no execution policy was bound to this worker")
        report = json.loads(self.execution_context.report_json)
        return {"profile": report["profile"], "acknowledgment": report["acknowledgment"],
            "python_preflight": report, "hard_required": False, "hard_verified": False,
            "os_network_verified": False, "os_filesystem_verified": False,
            "limitations": list(LIMITATIONS),
            "observation_scope": "guarded Python operations and controlled provider boundaries only",
            "observed_integrity_violations": list(self.ledger.snapshot())}

    def install(self) -> None:
        global _ACTIVE
        if _ACTIVE is not None:
            self.deny("bootstrap", "duplicate_bootstrap")
        unsafe = [name for name in sys.modules if name == "src" or name.startswith("src.")
                  or name == "dotenv" or name.startswith("dotenv.")
                  or any(name == blocked or name.startswith(blocked + ".")
                         for blocked in BLOCKED_IMPORTS)]
        if unsafe:
            self.deny("bootstrap", "application_or_service_imported_before_bootstrap", unsafe[0])
        # The worker creates its own directory; callers cannot bless arbitrary paths.
        self._temporary = tempfile.TemporaryDirectory(prefix="truthlens-week7-")
        self.root = Path(self._temporary.name).resolve()
        # -S suppresses venv site initialization on Python 3.12. Restore only the
        # active interpreter's installed packages, without executing .pth files
        # or sitecustomize. The same venv prefix is readable in normal startup.
        interpreter_prefix = Path(sys.executable).resolve().parent.parent
        dependency_roots: tuple[Path, ...] = ()
        if (interpreter_prefix / "pyvenv.cfg").is_file():
            candidates = (interpreter_prefix / "Lib/site-packages",
                interpreter_prefix / f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages")
            dependency_roots = tuple(path.resolve() for path in candidates if path.is_dir())
            for path in dependency_roots:
                if str(path) not in sys.path:
                    sys.path.append(str(path))
        self._read_roots = tuple(path.resolve() for path in (
            Path(sys.base_prefix), Path(sys.prefix), self.repository / "src",
            self.repository / "prompts", self.repository / "scripts",
            self.repository / "docs/evaluation",
        )) + dependency_roots
        environment = clean_environment(self.root)
        os.environ.clear()
        os.environ.update(environment)
        sys.dont_write_bytecode = True
        os.chdir(self.root)
        sys.meta_path.insert(0, _ImportTripwire(self))
        # Config imports dotenv even when no environment file is requested. Supply
        # an inert package; every loading/parsing/discovery entry point is denied.
        dotenv = types.ModuleType("dotenv")
        dotenv.__path__ = []
        def deny_dotenv(*args: Any, **kwargs: Any) -> None:
            self.deny("secrets", "dotenv_loading")
        for name in ("load_dotenv", "dotenv_values", "find_dotenv", "set_key", "unset_key"):
            setattr(dotenv, name, deny_dotenv)
        sys.modules["dotenv"] = dotenv
        sys.modules["dotenv.main"] = dotenv
        sys.addaudithook(self._audit)
        # This worker has no network capability. Advertise no IPv6 so urllib3's
        # import-time capability probe does not attempt to allocate/bind a socket.
        # IPv4/IPv6 socket constructors and aliases remain audit-blocked below.
        socket.has_ipv6 = False
        # Keep socket.socket a type for offline dependency imports (e.g. ssl).
        # Its native allocation and aliases are blocked by the audit hook.
        for name in ("create_connection", "getaddrinfo", "gethostbyname",
                     "gethostbyname_ex", "gethostbyaddr", "getnameinfo", "socketpair"):
            if hasattr(socket, name):
                setattr(socket, name, self._network_guard(name))
        sqlite3.connect = self.connect
        sqlite3.dbapi2.connect = self.connect
        _ACTIVE = self

    def _network_guard(self, name: str) -> Callable[..., Any]:
        def blocked(*args: Any, **kwargs: Any) -> None:
            self.deny("network", "socket." + name)
        return blocked

    def install_disabled_tracing(self) -> None:
        """Inert compatibility surface for LangGraph's mandatory tracing imports.

        Never load the real SDK, relax an import tripwire, or permit a client.
        Unknown tracing APIs still fail. This changes disabled tracing plumbing,
        not graph scheduling, callbacks, state transitions or tool permissions.
        """
        if _ACTIVE is not self:
            self.deny("bootstrap", "tracing_facade_before_bootstrap")
        if "langsmith" in sys.modules:
            if sys.modules["langsmith"] is getattr(self, "_disabled_tracing", None):
                return
            self.deny("initialization", "unexpected_preloaded_tracing_module")
        def forbidden(*args: Any, **kwargs: Any) -> None:
            self.deny("initialization", "langsmith.client_or_trace_initialization")
        class DisabledClient:
            def __new__(cls, *args: Any, **kwargs: Any) -> Any:
                forbidden()
        class DisabledRunTree:
            def __new__(cls, *args: Any, **kwargs: Any) -> Any:
                forbidden()
        def context() -> dict[str, Any]:
            return {"enabled": False, "parent": None, "metadata": None,
                    "tags": None, "project_name": None, "client": None}
        def set_context(value: dict[str, Any]) -> None:
            if value.get("enabled") or value.get("parent") is not None or value.get("client") is not None:
                forbidden()
        modules = {}
        for name in ("langsmith", "langsmith.run_helpers", "langsmith.run_trees",
                     "langsmith.utils", "langsmith.client"):
            module = types.ModuleType(name)
            module.__spec__ = ModuleSpec(name, loader=None, origin="week7-disabled-tracing")
            modules[name] = module
        root = modules["langsmith"]
        root.__path__ = []
        root.__version__ = "0+week7-disabled"
        root.Client, root.RunTree = DisabledClient, DisabledRunTree
        root.get_tracing_context = context
        root.get_current_run_tree = lambda: None
        helpers = modules["langsmith.run_helpers"]
        helpers.get_tracing_context, helpers._set_tracing_context = context, set_context
        helpers.get_current_run_tree = lambda: None
        trees = modules["langsmith.run_trees"]
        trees._CLIENT, trees.RunTree, trees.get_cached_client = None, DisabledRunTree, forbidden
        utilities = modules["langsmith.utils"]
        utilities.tracing_is_enabled = lambda *args, **kwargs: False
        utilities.get_tracer_project = lambda *args, **kwargs: "week7-disabled"
        utilities.LangSmithError = type("LangSmithError", (RuntimeError,), {})
        modules["langsmith.client"].Client = DisabledClient
        for name, module in modules.items():
            if name != "langsmith":
                setattr(root, name.rsplit(".", 1)[-1], module)
            sys.modules[name] = module
        self._disabled_tracing = root

    def install_disabled_http_cli(self) -> None:
        """Disable optional HTTPX CLI import, which loads ctypes on Windows.

        HTTPX core types required by LangGraph remain real. No console code,
        native loader or network client is initialized by this inert module.
        """
        if _ACTIVE is not self:
            self.deny("bootstrap", "http_cli_facade_before_bootstrap")
        name = "httpx._main"
        if name in sys.modules:
            if sys.modules[name] is getattr(self, "_disabled_http_cli", None):
                return
            self.deny("initialization", "unexpected_preloaded_http_cli")
        module = types.ModuleType(name)
        module.__spec__ = ModuleSpec(name, loader=None, origin="week7-disabled-http-cli")
        def denied(*args: Any, **kwargs: Any) -> None:
            self.deny("initialization", "httpx.cli_execution")
        module.main = denied
        sys.modules[name] = module
        self._disabled_http_cli = module

    def install_router_annotation(self) -> None:
        """Supply only the router's Container annotation, never production wiring."""
        if _ACTIVE is not self:
            self.deny("bootstrap", "router_annotation_before_bootstrap")
        name = "src.container"
        if name in sys.modules:
            if sys.modules[name] is getattr(self, "_router_annotation", None):
                return
            self.deny("initialization", "unexpected_preloaded_container")
        worker = self
        class ContainerAnnotation:
            def __new__(cls, *args: Any, **kwargs: Any) -> Any:
                worker.deny("initialization", "production_container_construction")
        module = types.ModuleType(name)
        module.__spec__ = ModuleSpec(name, loader=None, origin="week7-router-annotation-only")
        module.Container = ContainerAnnotation
        sys.modules[name] = module
        self._router_annotation = module

    def _path(self, value: Any, operation: str) -> Path:
        if isinstance(value, int) or not isinstance(value, (str, bytes, os.PathLike)):
            self.deny("filesystem", operation, "unapproved file descriptor or path type")
        try:
            return Path(os.fsdecode(value)).resolve()
        except (OSError, ValueError, RuntimeError):
            self.deny("filesystem", operation, "invalid path")
        raise AssertionError("unreachable")

    def file_access(self, value: Any, operation: str, write: bool = False) -> Path:
        path = self._path(value, operation)
        if any(part.lower() == ".env" or part.lower().startswith(".env.") for part in path.parts):
            self.deny("secrets", operation, "environment file")
        owned = self.root is not None and _under(path, self.root)
        protected = any(_under(path, self.repository / name) for name in ("data", "knowledge", "evidence"))
        database = any(path.name.lower().endswith(suffix) for suffix in (
            ".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".db-journal",
            ".sqlite3-wal", ".sqlite3-shm", ".sqlite3-journal"))
        if not owned and (protected or database):
            self.deny("filesystem", operation, "production data or index path")
        if write and not owned:
            self.deny("filesystem", operation, "write outside worker-owned temporary root")
        allowed = owned or any(_under(path, root) for root in self._read_roots)
        # Python's importer may enumerate the repository root, but cannot open
        # arbitrary root files, .git, databases, corpus, or index directories.
        allowed = allowed or (path == self.repository and operation in {"os.listdir", "os.scandir"})
        if not allowed:
            self.deny("filesystem", operation, "read outside approved roots")
        return path

    def database_path(self, name: str = "investigations.sqlite3") -> Path:
        if self.root is None:
            self.deny("bootstrap", "database_before_bootstrap")
        if not isinstance(name, str) or not name or Path(name).name != name or ":" in name or name in {".", ".."}:
            self.deny("database", "allocate", "invalid database basename")
        path = (self.root / name).resolve()
        self.file_access(path, "database.allocate", write=True)
        self._databases.add(path)
        return path

    def check_database(self, database: Any) -> Path:
        path = self._path(database, "sqlite3.connect")
        if path not in self._databases or self.root is None or not _under(path, self.root):
            self.deny("database", "sqlite3.connect", "database not explicitly allocated by this worker")
        return path

    def release_database(self, database: Any) -> None:
        """Dispose only a database explicitly allocated by this worker."""
        path = self.check_database(database)
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(str(path) + suffix)
            self.file_access(candidate, "database.dispose", write=True)
            candidate.unlink(missing_ok=True)
        self._databases.remove(path)

    def connect(self, database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        self.check_database(database)
        if args or kwargs.get("uri") or "factory" in kwargs:
            self.deny("database", "sqlite3.connect", "URI, positional options or custom factory not permitted")
        worker = self
        class GuardedConnection(sqlite3.Connection):
            def enable_load_extension(self, enabled: bool) -> None:
                worker.deny("database", "sqlite.load_extension")

            def load_extension(self, *args: Any, **kwargs: Any) -> None:
                worker.deny("database", "sqlite.load_extension")

            def set_authorizer(self, *args: Any, **kwargs: Any) -> None:
                worker.deny("database", "sqlite.replace_authorizer")

        connection = self._connect(database, factory=GuardedConnection, **kwargs)
        def authorizer(action: int, arg1: Any, arg2: Any, *rest: Any) -> int:
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) or (
                    action == sqlite3.SQLITE_FUNCTION and str(arg2).lower() == "load_extension"):
                # SQLite converts callback failures into DatabaseError, so record
                # independently and explicitly return DENY rather than losing it.
                self.ledger.record("database", "sqlite.unauthorized_operation")
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        sqlite3.Connection.set_authorizer(connection, authorizer)
        return connection

    def _audit(self, event: str, args: tuple[Any, ...]) -> None:
        if event.startswith("socket."):
            self.deny("network", event)
        if event.startswith(("subprocess.", "os.spawn", "os.exec", "os.posix_spawn")) or event in {
                "os.system", "os.fork", "os.forkpty", "os.startfile", "os.startfile/2",
                "_winapi.CreateProcess", "pty.spawn"}:
            self.deny("process", event)
        if event == "open":
            path, mode, flags = args
            write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
            write = bool(flags & write_flags) or (isinstance(mode, str) and any(c in mode for c in "wax+"))
            self.file_access(path, event, write=write)
        elif event in {"os.listdir", "os.scandir"}:
            self.file_access(args[0] if args[0] is not None else Path.cwd(), event)
        elif event in {"os.link", "os.symlink"}:
            self.deny("filesystem", event, "links not permitted in workers")
        elif event in {"os.rename", "os.replace"}:
            if any(fd not in (None, -1) for fd in args[2:]):
                self.deny("filesystem", event, "directory descriptors not permitted")
            for path in args[:2]:
                self.file_access(path, event, write=True)
        elif event in {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.utime", "os.truncate"}:
            # dir_fd is last for these CPython audit events (truncate has none).
            if event in {"os.remove", "os.rmdir"} and len(args) > 1 and args[1] not in (None, -1):
                self.deny("filesystem", event, "directory descriptors not permitted")
            if event in {"os.mkdir", "os.chmod", "os.utime"} and len(args) > 2 and args[-1] not in (None, -1):
                self.deny("filesystem", event, "directory descriptors not permitted")
            self.file_access(args[0], event, write=True)
        elif event == "os.chdir":
            if not (self._closing and self._path(args[0], event) == self._initial_cwd):
                self.file_access(args[0], event, write=True)
        elif event == "sqlite3.connect":
            self.check_database(args[0])
        elif event in {"sqlite3.enable_load_extension", "sqlite3.load_extension", "ctypes.dlopen"}:
            self.deny("initialization", event)

    def close(self) -> None:
        if self._temporary is not None:
            # Windows cannot delete a process's current directory. This one
            # narrowly allowed return is solely for owned-resource teardown.
            self._closing = True
            os.chdir(self._initial_cwd)
            self._temporary.cleanup()
            self._temporary = None


def bootstrap(repository: Path, ledger: IntegrityLedger | None = None, *,
              execution_context: dict[str, Any] | None = None,
              run_id: str | None = None, worker_id: str | None = None) -> WorkerIsolation:
    worker = WorkerIsolation(repository, ledger if ledger is not None else IntegrityLedger())
    if execution_context is not None:
        try:
            context = ExecutionContext.from_wire(execution_context)
            if (context.run_id != run_id or context.worker_id != worker_id
                    or context.repository != str(repository.resolve())):
                raise PolicyError("run/worker/repository context mismatch")
            report = json.loads(context.report_json)
            _verified_report(report, repository)
            binding = report.get("worker_binding")
            if (type(binding) is not dict or set(binding) not in (
                    {"run_id", "worker_id", "repository"}, {"run_id", "worker_id", "repository", "request_sha256"})
                    or any(binding.get(k) != v for k, v in {"run_id": run_id, "worker_id": worker_id,
                                                           "repository": str(repository.resolve())}.items())):
                raise PolicyError("standalone preflight is not worker execution authorization")
            worker.execution_context = context
        except (PolicyError, ValueError, TypeError) as error:
            worker.ledger.record("policy", "bootstrap_context_rejected")
            raise PolicyError("worker policy rejected: " + str(error)) from error
    elif run_id is not None or worker_id is not None:
        raise PolicyError("run/worker identity requires explicit execution context")
    worker.install()
    return worker


def _stream(prefix: str, value: Any) -> None:
    # stdout is an inherited pipe; no filesystem path or external service is used.
    data = (prefix + json.dumps(value, ensure_ascii=True) + "\n").encode("utf-8")
    os.write(1, data)


def _worker_probe(repository: Path, probe: str) -> int:
    ledger = IntegrityLedger(lambda event: _stream(EVENT_PREFIX, event))
    checks: dict[str, bool] = {}
    worker: WorkerIsolation | None = None
    def blocked(name: str, category: str, operation: Callable[[], Any]) -> None:
        before = len(ledger.snapshot())
        try:
            operation()
        except (IsolationViolation, sqlite3.DatabaseError):
            events = ledger.snapshot()
            checks[name] = len(events) == before + 1 and events[-1]["category"] == category
        else:
            checks[name] = False
    try:
        if probe == "late_bootstrap":
            # Synthetic module only: never import TruthLens to test ordering.
            sys.modules["src.synthetic_preloaded"] = types.ModuleType("src.synthetic_preloaded")
            blocked("bootstrap_ordering", "bootstrap", lambda: bootstrap(repository, ledger))
        else:
            worker = bootstrap(repository, ledger)
            checks["bootstrap_before_application"] = not any(
                name == "src" or name.startswith("src.") for name in sys.modules)
            checks["no_secret_environment"] = set(os.environ) <= set(clean_environment(worker.root))
            checks["tracing_disabled"] = os.environ.get("LANGSMITH_TRACING") == "false"
            path = worker.database_path()
            with worker.connect(path) as connection:
                connection.execute("CREATE TABLE probe (value INTEGER)")
                connection.execute("INSERT INTO probe VALUES (23)")
                checks["owned_database_roundtrip"] = connection.execute("SELECT value FROM probe").fetchone() == (23,)
                blocked("sqlite_attach", "database", lambda: connection.execute(
                    "ATTACH DATABASE ? AS other", (str(worker.root / "not-allocated.sqlite3"),)))
                blocked("sqlite_extension", "database", lambda: connection.enable_load_extension(True))
            connection.close()
            blocked("unallocated_database", "database", lambda: sqlite3.connect(worker.root / "unallocated.sqlite3"))
            blocked("uri_database", "database", lambda: sqlite3.connect("file:probe?mode=memory", uri=True))
            blocked("database_traversal", "database", lambda: worker.database_path("../outside.sqlite3"))
            # Synthetic absent paths; guards must reject before attempting an OS open.
            outside = worker.root.parent / (worker.root.name + "-unauthorized-canary")
            blocked("outside_read", "filesystem", lambda: outside.read_bytes())
            blocked("outside_write", "filesystem", lambda: outside.write_text("must never be written"))
            blocked("production_database", "database", lambda: sqlite3.connect(repository / "data/__week7_no_such_database__.db"))
            blocked("corpus_index", "filesystem", lambda: (repository / "knowledge/__week7_no_such_index__").read_bytes())
            blocked("environment_file", "secrets", lambda: (worker.root / ".env").read_bytes())
            blocked("dotenv_loader", "secrets", lambda: sys.modules["dotenv"].load_dotenv())
            blocked("model_sdk", "initialization", lambda: __import__("openai"))
            blocked("search_sdk", "initialization", lambda: __import__("tavily"))
            blocked("tracing_import", "initialization", lambda: __import__("langsmith"))
            # Guards run before dummy address resolution, socket creation or process
            # launch. No listener, actual DNS, shell command or network is attempted.
            blocked("socket", "network", lambda: socket.socket())
            blocked("socket_audit_alias", "network", lambda: _socket.socket())
            blocked("dns", "network", lambda: socket.getaddrinfo("week7-dummy.invalid", 0))
            blocked("connection", "network", lambda: socket.create_connection(("127.0.0.1", 0)))
            blocked("subprocess", "process", lambda: subprocess.Popen(["week7-must-not-start"]))
            blocked("shell", "process", lambda: os.system("week7-must-not-start"))
            blocked("native_loader", "initialization", lambda: __import__("ctypes"))
            snapshot = ledger.snapshot()
            snapshot[0]["category"] = "changed copy"
            checks["ledger_snapshot_independent"] = ledger.snapshot()[0]["category"] != "changed copy"
            blocked("caught_violation_remains", "network", lambda: socket.socket())
            try:
                ledger.require_clean()
            except IsolationViolation:
                checks["ledger_detects_caught_errors"] = True
            # Positive file roundtrip stays strictly inside owned temporary storage.
            local = worker.root / "canary.txt"
            local.write_text("temporary", encoding="utf-8")
            checks["owned_file_roundtrip"] = local.read_text(encoding="utf-8") == "temporary"
            checks["outside_canary_not_written"] = not outside.exists()
        passed = bool(checks) and all(checks.values())
        report = {"passed": passed, "checks": checks, "events": len(ledger.snapshot()),
                  "temporary_root": str(worker.root) if worker is not None else None,
                  "hard_isolation": hard_isolation_status(), "execution_authorized": False}
        if worker is not None:
            worker.close()
        _stream(REPORT_PREFIX, report)
        return 0 if passed else 1
    except BaseException as error:
        if worker is not None:
            worker.close()
        _stream(REPORT_PREFIX, {"passed": False, "error_type": type(error).__name__,
            "checks": checks, "events": len(ledger.snapshot()), "execution_authorized": False,
            "temporary_root": str(worker.root) if worker is not None else None})
        return 1


def probe_worker(repository: Path, probe: str = "guards", timeout: float = 20) -> dict[str, Any]:
    """Supervisor: no application imports. Launch with no site startup or bytecode writes."""
    if probe not in {"guards", "late_bootstrap"}:
        raise ValueError("unsupported isolation probe")
    command = [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()),
               "--worker-probe", probe, "--repository", str(repository.resolve())]
    timed_out = False
    try:
        # The parent owns this entire envelope and cleans it independently of any
        # worker-reported path, even if startup, parsing or a guard probe fails.
        with tempfile.TemporaryDirectory(prefix="truthlens-week7-supervisor-") as owned:
            result = subprocess.run(command, env=clean_environment(Path(owned)),
                                    stdin=subprocess.DEVNULL, capture_output=True,
                                    text=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        # subprocess.run kills and waits for its child. Preserve already emitted
        # ledger entries instead of losing evidence when a worker times out.
        stdout = error.stdout or b""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        result = subprocess.CompletedProcess(command, -1, stdout=stdout, stderr="worker timeout")
        timed_out = True
    except OSError:
        return {"passed": False, "error": "worker_launch_or_timeout", "integrity_ledger": [],
                "execution_authorized": False}
    ledger = []
    reports = []
    unexpected = False
    for line in result.stdout.splitlines():
        try:
            if line.startswith(EVENT_PREFIX):
                event = json.loads(line[len(EVENT_PREFIX):])
                if (type(event) is dict and set(event) == {"sequence", "category", "operation", "target"}
                        and type(event["sequence"]) is int
                        and all(type(event[key]) is str for key in ("category", "operation", "target"))):
                    ledger.append(event)
                else:
                    unexpected = True
            elif line.startswith(REPORT_PREFIX):
                report = json.loads(line[len(REPORT_PREFIX):])
                if type(report) is dict:
                    reports.append(report)
                else:
                    unexpected = True
            else:
                unexpected = True
        except json.JSONDecodeError:
            unexpected = True
    report = reports[0] if len(reports) == 1 else {"passed": False}
    sequences_ok = [event.get("sequence") for event in ledger] == list(range(1, len(ledger) + 1))
    checks = report.get("checks")
    checks_ok = type(checks) is dict and bool(checks) and all(value is True for value in checks.values())
    report["passed"] = (report.get("passed") is True and result.returncode == 0 and
                        checks_ok and not unexpected and not result.stderr and sequences_ok and
                        report.get("events") == len(ledger))
    report["integrity_ledger"] = ledger
    report["worker_exit_code"] = result.returncode
    if timed_out:
        report["error"] = "worker_timeout"
    report["temporary_cleanup_complete"] = True
    report["execution_authorized"] = False
    report["hard_isolation"] = hard_isolation_status()
    return report


_GUARD_CHECKS = frozenset({"bootstrap_before_application", "no_secret_environment", "tracing_disabled",
    "owned_database_roundtrip", "sqlite_attach", "sqlite_extension", "unallocated_database", "uri_database",
    "database_traversal", "outside_read", "outside_write", "production_database", "corpus_index",
    "environment_file", "dotenv_loader", "model_sdk", "search_sdk", "tracing_import", "socket",
    "socket_audit_alias", "dns", "connection", "subprocess", "shell", "native_loader",
    "ledger_snapshot_independent", "caught_violation_remains", "ledger_detects_caught_errors",
    "owned_file_roundtrip", "outside_canary_not_written"})


def _probes_pass(probes: Any) -> bool:
    if type(probes) is not dict or set(probes) != {"guards", "late_bootstrap"}:
        return False
    for name, probe in probes.items():
        if type(probe) is not dict:
            return False
        checks = probe.get("checks")
        events = probe.get("integrity_ledger")
        if (probe.get("passed") is not True or type(probe.get("worker_exit_code")) is not int
                or probe["worker_exit_code"] != 0
                or "error" in probe or probe.get("temporary_cleanup_complete") is not True
                or probe.get("execution_authorized") is not False or type(checks) is not dict
                or set(checks) != (_GUARD_CHECKS if name == "guards" else {"bootstrap_ordering"})
                or not all(v is True for v in checks.values()) or type(events) is not list
                or not events or type(probe.get("events")) is not int or probe["events"] != len(events)):
            return False
        for index, event in enumerate(events, 1):
            if (type(event) is not dict or set(event) != {"sequence", "category", "operation", "target"}
                    or type(event["sequence"]) is not int or event["sequence"] != index
                    or not all(type(event[k]) is str for k in ("category", "operation", "target"))):
                return False
    return True


def preflight(repository: Path, python_only: bool = False, *,
              policy: IsolationPolicy | None = None) -> tuple[int, dict[str, Any]]:
    policy = IsolationPolicy() if policy is None else policy
    if not isinstance(policy, IsolationPolicy):
        raise PolicyError("explicit valid isolation policy required")
    if python_only and policy.profile != "hard":
        raise PolicyError("--python-only is diagnostic; cannot select controlled execution")
    probes = {}
    for name in ("guards", "late_bootstrap"):
        try:
            probes[name] = probe_worker(repository, name)
        except (subprocess.TimeoutExpired, OSError, ValueError, TypeError) as error:
            probes[name] = {"passed": False, "error": type(error).__name__}
    python_passed = _probes_pass(probes)
    report = {"python_safeguards_passed": python_passed, "probes": probes,
              "hard_isolation": hard_isolation_status(), "execution_authorized": False,
              "diagnostic_only": python_only, "scenarios_executed": 0,
              "profile": policy.profile,
              "acknowledgment": ACKNOWLEDGMENT if policy.acknowledge_no_hard_sandbox else None,
              "interpreter": interpreter_identity(), "harness": harness_identity(repository),
              "limitations": list(LIMITATIONS),
              "eligible_for_controlled_execution": (python_passed and not python_only
                  and policy.profile == "controlled-offline" and sys.platform == "win32")}
    report["report_sha256"] = _digest(report)
    if not python_passed:
        return 1, report
    if policy.profile == "controlled-offline":
        return (0 if report["eligible_for_controlled_execution"] else 2), report
    if not python_only:
        return 2, report
    return 0, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker-probe", choices=("guards", "late_bootstrap"), required=True)
    parser.add_argument("--repository", type=Path, required=True)
    args = parser.parse_args(argv)
    return _worker_probe(args.repository, args.worker_probe)


if __name__ == "__main__":
    raise SystemExit(main())
