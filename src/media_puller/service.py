from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION, __version__
from .adapters import InstagramAdapter, RedditAdapter, TelegramAdapter
from .adapters.base import Adapter, AdapterContext
from .config import AppConfig
from .errors import ErrorCode, MediaPullerError
from .locks import backend_lock
from .manifest import load_manifest, pull_manifest
from .models import JobRecord, JobStatus, Platform, PullRequest
from .runner import CommandRunner, redact_command
from .store import JobStore
from .tools import ToolRegistry
from .urls import canonicalize_url, detect_platform
from .verify import MEDIA_EXTENSIONS, VerificationOptions, verify_path


class MediaPullerService:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.tools = ToolRegistry(config)
        self._store: JobStore | None = None
        self.runner = CommandRunner()
        self.adapters: dict[Platform, Adapter] = {
            Platform.TELEGRAM: TelegramAdapter(),
            Platform.INSTAGRAM: InstagramAdapter(),
            Platform.REDDIT: RedditAdapter(),
        }

    @property
    def store(self) -> JobStore:
        if self._store is None:
            self._store = JobStore(self.config.state_dir)
        return self._store

    def doctor(self) -> dict[str, Any]:
        tools = [item.to_dict() for item in self.tools.inspect_all()]

        def is_ready(item: dict[str, Any], name: str) -> bool:
            return bool(
                item["name"] == name
                and item["available"]
                and item.get("version_match") is not False
                and item.get("hash_match") is not False
            )

        required_ready = {
            "telegram": any(
                is_ready(item, "tdl") for item in tools
            ),
            "instagram": any(
                is_ready(item, "instaloader") for item in tools
            ),
            "reddit": any(
                is_ready(item, "gallery-dl") for item in tools
            ),
            "verification": any(
                is_ready(item, "ffprobe") for item in tools
            ),
        }
        warnings = [
            f"{item['name']}: {item['warning']}"
            for item in tools
            if item.get("warning")
        ]
        return {
            "state_dir": str(self.config.state_dir),
            "config": str(self.config.source_path) if self.config.source_path else None,
            "tools": tools,
            "capabilities": required_ready,
            "warnings": warnings,
            "ok": required_ready["telegram"] and required_ready["verification"],
        }

    def _prepare_pull(
        self, request: PullRequest
    ) -> tuple[PullRequest, Platform, Adapter]:
        request.target = canonicalize_url(request.target)
        request.output_dir = request.output_dir.expanduser().resolve()
        platform = detect_platform(request.target)
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise MediaPullerError(
                ErrorCode.UNSUPPORTED_TARGET, "No adapter is available for this URL."
            )
        if request.backend not in {"auto", adapter.backend}:
            raise MediaPullerError(
                ErrorCode.INVALID_ARGUMENT,
                f"Backend {request.backend} is incompatible with {platform.value}.",
            )
        return request, platform, adapter

    def plan_pull(self, request: PullRequest) -> dict[str, Any]:
        request, platform, adapter = self._prepare_pull(request)
        context = AdapterContext(
            config=self.config,
            tools=self.tools,
            job_id="dry-run",
            job_dir=self.config.state_dir / "jobs" / "dry-run",
            dry_run=True,
        )
        commands = adapter.plan(request, context)
        return {
            "dry_run": True,
            "platform": platform.value,
            "backend": adapter.backend,
            "target": request.target,
            "output_dir": str(request.output_dir),
            "limits": self._safe_limits(request.to_dict()),
            "commands": [
                {
                    "stage": command.stage,
                    "args": redact_command(command.args),
                    "timeout_seconds": command.timeout_seconds,
                    "max_new_bytes": command.max_new_bytes,
                }
                for command in commands
            ],
            "writes": False,
        }

    def probe(self, target: str) -> dict[str, Any]:
        canonical = canonicalize_url(target)
        platform = detect_platform(canonical)
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise MediaPullerError(
                ErrorCode.UNSUPPORTED_TARGET,
                "No adapter is available for this URL.",
                {"platform": platform.value},
            )
        return adapter.probe(canonical, self.tools).to_dict()

    def auth_telegram(self, desktop_path: Path | None = None) -> dict[str, Any]:
        adapter = TelegramAdapter()
        context = AdapterContext(
            config=self.config,
            tools=self.tools,
            job_id="auth",
            job_dir=self.config.state_dir / "auth" / "tdl",
        )
        lock_path = (
            self.config.state_dir / "locks" / f"{adapter.lock_name(context)}.lock"
        )
        with backend_lock(lock_path, adapter.backend):
            returncode = self.runner.run_interactive(
                adapter.auth_command(context, desktop_path)
            )
        if returncode != 0:
            raise MediaPullerError(
                ErrorCode.AUTH_REQUIRED,
                "tdl did not complete Telegram Desktop session import.",
                {"exit_code": returncode},
            )
        return {
            "ok": True,
            "backend": "tdl",
            "namespace": self.config.tdl_namespace,
            "storage": "local private state",
        }

    def pull(self, request: PullRequest) -> dict[str, Any]:
        request, platform, adapter = self._prepare_pull(request)
        request.output_dir.mkdir(parents=True, exist_ok=True)
        job = self.store.create(
            platform=platform.value,
            backend=adapter.backend,
            target=request.target,
            output_dir=request.output_dir,
            options=request.to_dict(),
        )
        return self._run_job(job, request, adapter, resume=False)

    def resume(self, job_id: str) -> dict[str, Any]:
        job = self.store.get(job_id)
        if job.platform == Platform.MANIFEST.value:
            return self._resume_manifest(job)
        request = PullRequest.from_dict(job.options)
        platform = Platform(job.platform)
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise MediaPullerError(
                ErrorCode.UNSUPPORTED_TARGET,
                f"Job platform is unsupported: {job.platform}",
            )
        return self._run_job(job, request, adapter, resume=True)

    def _run_job(
        self,
        job: JobRecord,
        request: PullRequest,
        adapter: Adapter,
        *,
        resume: bool,
    ) -> dict[str, Any]:
        self.store.update(job.id, status=JobStatus.RUNNING, message="backend running")
        context = AdapterContext(
            config=self.config,
            tools=self.tools,
            job_id=job.id,
            job_dir=self.store.job_dir(job.id),
            resume=resume,
        )
        log_path = Path(job.log_path)
        stages: list[dict[str, Any]] = []
        try:
            commands = adapter.plan(request, context)
            lock_path = (
                self.config.state_dir / "locks" / f"{adapter.lock_name(context)}.lock"
            )
            with backend_lock(lock_path, adapter.backend):
                for command in commands:
                    result = self.runner.run(command, log_path)
                    stages.append(
                        {
                            "stage": result.stage,
                            "exit_code": result.returncode,
                            "duration_seconds": result.duration_seconds,
                            "timed_out": result.timed_out,
                            "budget_exceeded": result.budget_exceeded,
                        }
                    )
                    failure = adapter.validate_success(result)
                    if failure:
                        raise failure
            verification = (
                self.verify(request.output_dir, deep=False, hashes=False)
                if request.verify
                else None
            )
            if verification is not None and not verification["ok"]:
                raise MediaPullerError(
                    ErrorCode.PARTIAL,
                    "Backend finished, but output verification failed.",
                    {"job_id": job.id, "verification": verification},
                )
            updated = self.store.update(
                job.id,
                status=JobStatus.SUCCEEDED,
                message="completed and verified"
                if verification is not None
                else "completed",
                exit_code=0,
            )
            payload = {
                "job": updated.to_dict(),
                "stages": stages,
                "verification": verification,
            }
            receipt = self._write_receipt(
                updated, stages=stages, verification=verification
            )
            payload["receipt"] = str(receipt)
            return payload
        except MediaPullerError as exc:
            status = (
                JobStatus.PARTIAL
                if exc.code in {ErrorCode.PARTIAL, ErrorCode.VERIFY_FAILED}
                else JobStatus.FAILED
            )
            updated = self.store.update(
                job.id,
                status=status,
                error_code=exc.code.value,
                message=exc.message,
                exit_code=exc.exit_code,
            )
            self._write_receipt(updated, stages=stages, error=exc)
            detail = dict(exc.detail or {})
            detail.setdefault("job_id", job.id)
            detail.setdefault("log", str(log_path))
            if exc.code == ErrorCode.BLOCKED_403 and job.platform in {
                Platform.INSTAGRAM.value,
                Platform.REDDIT.value,
            }:
                detail.setdefault(
                    "fallback", "managed-browser discovery + pull-manifest"
                )
            raise MediaPullerError(
                exc.code, exc.message, detail, exc.retryable
            ) from exc
        except Exception as exc:
            wrapped = MediaPullerError(
                ErrorCode.INTERNAL_ERROR,
                "Unexpected backend failure.",
                {"job_id": job.id, "exception": type(exc).__name__},
            )
            updated = self.store.update(
                job.id,
                status=JobStatus.FAILED,
                error_code=wrapped.code.value,
                message=wrapped.message,
                exit_code=wrapped.exit_code,
            )
            self._write_receipt(updated, stages=stages, error=wrapped)
            raise wrapped from exc

    def verify(self, path: Path, *, deep: bool, hashes: bool) -> dict[str, Any]:
        return verify_path(
            path,
            VerificationOptions(
                ffprobe=self.tools.resolve_trusted("ffprobe"),
                ffmpeg=self.tools.resolve_trusted("ffmpeg"),
                deep=deep,
                hashes=hashes,
            ),
        )

    def pull_manifest(
        self,
        manifest_path: Path,
        output_dir: Path,
        *,
        concurrency: int,
        max_items: int | None,
        max_bytes: int | None,
        timeout_seconds: int,
        verify: bool,
    ) -> dict[str, Any]:
        manifest_path = manifest_path.expanduser().resolve()
        document = load_manifest(manifest_path)
        if max_items is not None:
            document.items = document.items[:max_items]
        output_dir = output_dir.expanduser().resolve()
        options = {
            "manifest_path": str(manifest_path),
            "output_dir": str(output_dir),
            "concurrency": concurrency,
            "max_items": max_items,
            "max_bytes": max_bytes,
            "timeout_seconds": timeout_seconds,
            "verify": verify,
        }
        job = self.store.create(
            platform=Platform.MANIFEST.value,
            backend="direct",
            target=document.source,
            output_dir=output_dir,
            options=options,
        )
        return self._run_manifest_job(job, document, options)

    def _resume_manifest(self, job: JobRecord) -> dict[str, Any]:
        manifest_path = Path(job.options["manifest_path"])
        document = load_manifest(manifest_path)
        max_items = job.options.get("max_items")
        if max_items is not None:
            document.items = document.items[: int(max_items)]
        return self._run_manifest_job(job, document, job.options)

    def _run_manifest_job(
        self,
        job: JobRecord,
        document: Any,
        options: dict[str, Any],
    ) -> dict[str, Any]:
        self.store.update(
            job.id, status=JobStatus.RUNNING, message="direct transfer running"
        )
        output_dir = Path(options["output_dir"])
        result = None
        verification = None
        try:
            result = pull_manifest(
                document,
                output_dir=output_dir,
                temp_dir=self.store.job_dir(job.id) / "transfer",
                ffmpeg=self.tools.resolve_trusted("ffmpeg"),
                concurrency=int(options.get("concurrency", 4)),
                max_bytes=options.get("max_bytes"),
                timeout_seconds=int(options.get("timeout_seconds", 21_600)),
            )
            verification = (
                self.verify(output_dir, deep=False, hashes=False)
                if options.get("verify", True)
                else None
            )
            if not result["ok"] or (
                verification is not None and not verification["ok"]
            ):
                raise MediaPullerError(
                    ErrorCode.PARTIAL,
                    "Manifest transfer completed partially.",
                    {
                        "job_id": job.id,
                        "transfer": result,
                        "verification": verification,
                    },
                )
            updated = self.store.update(
                job.id,
                status=JobStatus.SUCCEEDED,
                message="completed and verified"
                if verification is not None
                else "completed",
                exit_code=0,
            )
            payload = {
                "job": updated.to_dict(),
                "transfer": result,
                "verification": verification,
            }
            receipt = self._write_receipt(
                updated,
                transfer=result,
                verification=verification,
            )
            payload["receipt"] = str(receipt)
            return payload
        except MediaPullerError as exc:
            status = (
                JobStatus.PARTIAL
                if exc.code in {ErrorCode.PARTIAL, ErrorCode.VERIFY_FAILED}
                else JobStatus.FAILED
            )
            updated = self.store.update(
                job.id,
                status=status,
                error_code=exc.code.value,
                message=exc.message,
                exit_code=exc.exit_code,
            )
            self._write_receipt(
                updated,
                transfer=result,
                verification=verification,
                error=exc,
            )
            detail = dict(exc.detail or {})
            detail.setdefault("job_id", job.id)
            raise MediaPullerError(
                exc.code, exc.message, detail, exc.retryable
            ) from exc
        except Exception as exc:
            wrapped = MediaPullerError(
                ErrorCode.INTERNAL_ERROR,
                "Unexpected manifest transfer failure.",
                {"job_id": job.id, "exception": type(exc).__name__},
            )
            updated = self.store.update(
                job.id,
                status=JobStatus.FAILED,
                error_code=wrapped.code.value,
                message=wrapped.message,
                exit_code=wrapped.exit_code,
            )
            self._write_receipt(updated, error=wrapped)
            raise wrapped from exc

    def status(self, job_id: str) -> dict[str, Any]:
        job = self.store.get(job_id)
        receipt_path = self.store.job_dir(job.id) / "receipt.json"
        receipt = None
        if receipt_path.exists():
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                receipt = {"error": "receipt unreadable"}
        return {
            "job": job.to_dict(),
            "progress": self._output_progress(Path(job.output_dir)),
            "receipt_path": str(receipt_path),
            "receipt": receipt,
        }

    @staticmethod
    def _safe_limits(options: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "timeout_seconds",
            "max_items",
            "max_bytes",
            "concurrency",
            "media_types",
            "include_profile_pic",
            "include_ephemeral",
            "verify",
        )
        return {key: options.get(key) for key in keys if key in options}

    @staticmethod
    def _verification_summary(
        verification: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        if verification is None:
            return None
        keys = (
            "ok",
            "files",
            "bytes",
            "images",
            "videos",
            "verification",
            "deep",
        )
        summary = {key: verification.get(key) for key in keys if key in verification}
        summary["invalid_count"] = len(verification.get("invalid", []))
        summary["unexpected_count"] = len(verification.get("unexpected", []))
        return summary

    @staticmethod
    def _transfer_summary(transfer: dict[str, Any] | None) -> dict[str, Any] | None:
        if transfer is None:
            return None
        summary = {
            key: transfer.get(key)
            for key in (
                "ok",
                "requested",
                "completed",
                "downloaded",
                "skipped",
                "transferred_bytes",
            )
            if key in transfer
        }
        summary["error_count"] = len(transfer.get("errors", []))
        return summary

    def _tool_receipt(self, job: JobRecord) -> list[dict[str, Any]]:
        names = {job.backend, "ffprobe", "ffmpeg"}
        backend_to_tool = {
            "direct": None,
            "tdl": "tdl",
            "instaloader": "instaloader",
            "gallery-dl": "gallery-dl",
        }
        names.discard(job.backend)
        backend_tool = backend_to_tool.get(job.backend)
        if backend_tool:
            names.add(backend_tool)
        tools: list[dict[str, Any]] = []
        for name in sorted(names):
            info = self.tools.inspect(name).to_dict()
            tools.append(
                {
                    key: info[key]
                    for key in (
                        "name",
                        "available",
                        "version",
                        "expected_version",
                        "version_match",
                        "sha256",
                        "expected_sha256",
                        "hash_match",
                    )
                    if key in info
                }
            )
        return tools

    def _write_receipt(
        self,
        job: JobRecord,
        *,
        stages: list[dict[str, Any]] | None = None,
        transfer: dict[str, Any] | None = None,
        verification: dict[str, Any] | None = None,
        error: MediaPullerError | None = None,
    ) -> Path:
        receipt_path = self.store.job_dir(job.id) / "receipt.json"
        receipt = {
            "schema_version": SCHEMA_VERSION,
            "media_puller_version": __version__,
            "job": {
                "id": job.id,
                "created_at": job.created_at,
                "completed_at": job.updated_at,
                "platform": job.platform,
                "backend": job.backend,
                "source": job.target,
                "output_dir": job.output_dir,
                "status": job.status,
                "exit_code": job.exit_code,
            },
            "limits": self._safe_limits(job.options),
            "tools": self._tool_receipt(job),
            "stages": stages or [],
            "transfer": self._transfer_summary(transfer),
            "verification": self._verification_summary(verification),
            "error": (
                {"code": error.code.value, "message": error.message}
                if error
                else None
            ),
        }
        temporary = receipt_path.with_suffix(".json.part")
        temporary.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, receipt_path)
        return receipt_path

    @staticmethod
    def _output_progress(path: Path) -> dict[str, Any]:
        progress = {"exists": path.exists(), "files": 0, "bytes": 0}
        if not path.exists():
            return progress
        candidates = [path] if path.is_file() else path.rglob("*")
        for candidate in candidates:
            if not candidate.is_file() or candidate.suffix.lower() not in MEDIA_EXTENSIONS:
                continue
            try:
                progress["files"] += 1
                progress["bytes"] += candidate.stat().st_size
            except OSError:
                continue
        return progress
