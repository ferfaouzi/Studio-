"""The pipeline: plan -> generate -> install -> test -> repair (bounded) -> package -> verify.

Every status shown to the user comes from what actually ran: step states are written as they
change, process output goes line by line to task_logs, and a task only succeeds when its
tests really passed and its artifact was verified.
"""

import copy
import os
import shutil
import threading
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app.ai_gateway.errors import GatewayError
from app.ai_gateway.router import Gateway
from app.core.config import get_settings
from app.execution import codegen, stacks, templates
from app.execution.logger import TaskLogger
from app.execution.sandbox import Sandbox, SandboxLimits, default_sandbox
from app.execution.workspace import Workspace, snapshot
from app.models import BuildArtifact, Project, Task
from app.models.enums import LogLevel, TaskStatus

STEPS = ["plan", "generate", "install", "test", "repair", "package", "verify"]


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Canceled(Exception):
    pass


class StepFailed(Exception):
    pass


class PipelineRunner:
    def __init__(
        self,
        factory: sessionmaker,
        *,
        sandbox: Sandbox | None = None,
        gateway_factory: Callable[[Session], Gateway] | None = None,
    ):
        self.factory = factory
        self.sandbox = sandbox or default_sandbox(get_settings().sandbox_backend)
        self.gateway_factory = gateway_factory or (lambda db: Gateway(db))

    # -- state helpers -----------------------------------------------------------
    def _set_step(self, db: Session, task: Task, name: str, status: str, **detail) -> None:
        result = copy.deepcopy(task.result or {})  # new objects so the JSON change is saved
        steps = {s["name"]: s for s in result.get("steps", [])}
        step = steps.get(name, {"name": name})
        step["status"] = status
        step.setdefault("started_at", _now())
        if status in ("succeeded", "failed", "skipped", "unavailable"):
            step["finished_at"] = _now()
        step.update(detail)
        steps[name] = step
        result["steps"] = [steps[n] for n in STEPS if n in steps]
        task.result = result
        db.commit()

    def _check_cancel(self, db: Session, task: Task) -> None:
        db.refresh(task, ["status"])
        if task.status == TaskStatus.canceled:
            raise Canceled()

    def _watch_cancel(self, task_id, stop: threading.Event, cancel: threading.Event) -> None:
        while not stop.wait(0.5):
            with self.factory() as s:
                t = s.get(Task, task_id)
                if t is None or t.status == TaskStatus.canceled:
                    cancel.set()
                    return

    def _run(self, cmd, ws: Workspace, log: TaskLogger, cancel, limits) -> stacks.Stack:
        log.log("$ " + " ".join(cmd), stream="command")
        env = {}
        if limits.network:  # the sandbox user cannot read root's CA bundle: hand it a copy
            for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "PIP_CERT"):
                src = os.environ.get(var)
                if src and Path(src).is_file():
                    dst = ws.root / ".tmp" / "ca.pem"
                    dst.parent.mkdir(exist_ok=True)
                    shutil.copyfile(src, dst)
                    env.update(
                        SSL_CERT_FILE=str(dst),
                        PIP_CERT=str(dst),
                        REQUESTS_CA_BUNDLE=str(dst),
                        NODE_EXTRA_CA_CERTS=str(dst),
                    )
                    break
        r = self.sandbox.run(cmd, ws.root, limits, log.output, cancel, env=env)
        log.flush()
        if r.canceled:
            raise Canceled()
        return r

    # -- main entry --------------------------------------------------------------------
    def run(self, task_id) -> None:
        db = self.factory()
        log = TaskLogger(self.factory, task_id)
        task = db.get(Task, task_id)
        if task is None or task.status not in (TaskStatus.queued, TaskStatus.failed):
            db.close()
            return
        task.status, task.started_at, task.attempt = (
            TaskStatus.running,
            datetime.now(UTC),
            task.attempt + 1,
        )
        task.result, task.error = {"steps": []}, None
        db.commit()
        stop, cancel = threading.Event(), threading.Event()
        watcher = threading.Thread(
            target=self._watch_cancel, args=(task_id, stop, cancel), daemon=True
        )
        watcher.start()
        try:
            self._pipeline(db, task, log, cancel)
            task.status = TaskStatus.succeeded
            log.log("Pipeline réussi : tests passés et artefact vérifié.")
        except Canceled:
            db.rollback()
            task = db.get(Task, task_id)
            task.status = TaskStatus.canceled
            log.log("Tâche annulée par l'utilisateur.", level=LogLevel.warning)
        except StepFailed as exc:
            task.status, task.error = TaskStatus.failed, str(exc)
            log.log(f"Échec : {exc}", level=LogLevel.error)
        except Exception as exc:  # unexpected engine bug: record it, never hide it
            db.rollback()
            task = db.get(Task, task_id)
            task.status, task.error = TaskStatus.failed, f"internal error: {exc!r}"
            log.log(f"Erreur interne : {exc!r}", level=LogLevel.error)
        finally:
            stop.set()
            task.finished_at = datetime.now(UTC)
            db.commit()
            log.flush()
            db.close()

    def _pipeline(self, db: Session, task: Task, log: TaskLogger, cancel) -> None:
        project = db.get(Project, task.project_id)
        if project is None:
            raise StepFailed("project not found")
        source = task.input.get("source", {})
        ws = Workspace(project.id)

        # 1. plan
        self._set_step(db, task, "plan", "running")
        kind = source.get("type")
        if kind not in ("template", "files", "ai"):
            self._set_step(db, task, "plan", "failed", error="unknown source type")
            raise StepFailed("unknown source type")
        self._set_step(db, task, "plan", "succeeded", source=kind)
        self._check_cancel(db, task)

        # 2. generate
        self._set_step(db, task, "generate", "running")
        gw = self.gateway_factory(db)
        try:
            if kind == "template":
                tpl = templates.TEMPLATES.get(source.get("template", ""))
                if tpl is None:
                    raise StepFailed(f"unknown template {source.get('template')!r}")
                files, note = tpl(source.get("name") or project.name), "template"
            elif kind == "files":
                files = {f["path"]: f["content"] for f in source.get("files", [])}
                note = "provided files"
            else:
                files, note, served = codegen.generate(
                    gw,
                    source.get("instruction", ""),
                    user_id=task.owner_id,
                    model_id=source.get("model_id"),
                )
                log.log(f"Code généré par {served['model']} ({served['provider']})")
        except (GatewayError, codegen.CodegenError) as exc:
            db.commit()
            self._set_step(db, task, "generate", "failed", error=str(exc))
            raise StepFailed(f"generation failed: {exc}") from exc
        if task.input.get("reset_workspace", True):
            ws.reset()
        for path, content in files.items():
            ws.write(path, content)
            log.log(f"fichier créé : {path}", data={"bytes": len(content)})
        self._set_step(db, task, "generate", "succeeded", files=len(files), note=note)
        self._check_cancel(db, task)

        # 3. install
        stack = stacks.detect(ws.root)
        if stack is None:
            self._set_step(db, task, "install", "failed", error="unsupported stack")
            raise StepFailed("could not detect a supported stack (python, node)")
        self._set_step(db, task, "install", "running", stack=stack.name)
        offline = SandboxLimits(network=False)
        online = SandboxLimits(network=True, timeout_seconds=900)
        for cmd in stack.offline_install:
            if not self._run(cmd, ws, log, cancel, offline).ok:
                self._set_step(db, task, "install", "failed")
                raise StepFailed(f"install step failed: {' '.join(cmd)}")
        for cmd in stack.install:  # dependency download: the only step with network
            if not self._run(cmd, ws, log, cancel, online).ok:
                self._set_step(db, task, "install", "failed")
                raise StepFailed(f"dependency installation failed: {' '.join(cmd)}")
        self._set_step(db, task, "install", "succeeded", stack=stack.name)
        self._check_cancel(db, task)

        # 4. test (+ 5. bounded repair)
        if stack.test is None:
            self._set_step(db, task, "test", "unavailable", reason="no tests found")
            raise StepFailed("no automated tests found: refusing to mark the project done")
        attempts = get_settings().max_repair_attempts
        repairs = 0
        while True:
            self._set_step(db, task, "test", "running", attempt=repairs + 1)
            r = self._run(stack.test, ws, log, cancel, SandboxLimits(network=False))
            summary = stacks.parse_test_summary(stack.name, r.output_tail)
            if r.ok:
                self._set_step(
                    db, task, "test", "succeeded", summary=summary, duration_ms=r.duration_ms
                )
                break
            self._set_step(
                db,
                task,
                "test",
                "failed",
                summary=summary,
                exit_code=r.exit_code,
                timed_out=r.timed_out,
            )
            if repairs >= attempts:
                self._set_step(db, task, "repair", "failed", attempts=repairs)
                raise StepFailed(f"tests still failing after {repairs} repair attempt(s)")
            repairs += 1
            self._set_step(db, task, "repair", "running", attempt=repairs)
            current = {p: ws.read(p) for p in ws.files() if not p.startswith(".tmp")}
            try:
                changed, why = codegen.repair(
                    gw,
                    current,
                    "\n".join(r.output_tail),
                    user_id=task.owner_id,
                    model_id=source.get("model_id"),
                )
            except (GatewayError, codegen.CodegenError) as exc:
                db.commit()
                self._set_step(db, task, "repair", "unavailable", error=str(exc))
                raise StepFailed(f"automatic repair unavailable: {exc}") from exc
            for path, content in changed.items():
                ws.write(path, content)
                log.log(f"réparation : {path} modifié")
            log.log(f"Explication de la réparation : {why}")
            self._set_step(db, task, "repair", "succeeded", attempt=repairs, files=sorted(changed))
            self._check_cancel(db, task)

        # 6. package
        self._set_step(db, task, "package", "running")
        version, blob = snapshot(db, project, ws, label=task.input.get("label"), task_id=task.id)
        self._set_step(
            db,
            task,
            "package",
            "succeeded",
            version=version.number,
            file_id=str(blob.id),
            bytes=blob.size_bytes,
        )

        # 7. verify: the artifact must be a readable ZIP holding every source file
        self._set_step(db, task, "verify", "running")
        from app.execution.workspace import read_blob

        try:
            z = zipfile.ZipFile(BytesIO(read_blob(blob)))
            bad = z.testzip()
            missing = set(version.manifest["files"]) - set(z.namelist())
        except zipfile.BadZipFile as exc:
            bad, missing = str(exc), set()
        if bad or missing:
            self._set_step(db, task, "verify", "failed", corrupt=bad, missing=sorted(missing))
            raise StepFailed("artifact verification failed")
        db.add(
            BuildArtifact(
                project_id=project.id,
                task_id=task.id,
                version_id=version.id,
                file_id=blob.id,
                artifact_type="source_zip",
                verified=True,
                report={"steps": task.result["steps"], "repairs": repairs},
            )
        )
        self._set_step(db, task, "verify", "succeeded", files=len(version.manifest["files"]))
