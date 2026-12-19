"""Isolated command execution.

Two backends share one interface:
- LocalSandbox: Linux namespaces + rlimits. New network namespace (no network unless
  allowed), unprivileged uid, CPU/memory/file-size/process limits, wall-clock timeout,
  scrubbed environment, workspace-only cwd. Used by the Windows/Linux worker and in
  environments without Docker.
- DockerSandbox: one throwaway container per run: non-root, --network none, cap-drop ALL,
  no-new-privileges, read-only root, CPU/memory/PIDs limits. The Docker socket is never
  mounted into the container.
"""

import functools
import logging
import os
import resource
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

Stream = Literal["stdout", "stderr"]
OnOutput = Callable[[Stream, str], None]
NOBODY = 65534


@dataclass(frozen=True)
class SandboxLimits:
    cpu_seconds: int = 120
    memory_mb: int = 2048
    file_size_mb: int = 256
    disk_mb: int = 1024  # whole workspace, checked after the run
    max_processes: int = 256
    timeout_seconds: int = 600
    network: bool = False


@dataclass
class RunResult:
    exit_code: int | None
    duration_ms: int
    timed_out: bool = False
    canceled: bool = False
    disk_exceeded: bool = False
    error: str | None = None
    output_tail: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.exit_code == 0
            and not self.timed_out
            and not self.canceled
            and not self.disk_exceeded
            and self.error is None
        )


class Sandbox(Protocol):
    name: str

    def run(
        self,
        cmd: list[str],
        workdir: Path,
        limits: SandboxLimits,
        on_output: OnOutput,
        cancel: threading.Event | None = None,
        env: dict[str, str] | None = None,
    ) -> RunResult: ...


def dir_size_mb(path: Path) -> float:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total / (1024 * 1024)


def _pump(pipe, stream: Stream, on_output: OnOutput, tail: list[str]) -> None:
    for raw in iter(pipe.readline, b""):
        line = raw.decode("utf-8", "replace").rstrip("\n")
        tail.append(f"[{stream}] {line}")
        if len(tail) > 200:
            del tail[:100]
        on_output(stream, line)
    pipe.close()


def _supervise(
    proc: subprocess.Popen,
    cmd_name: str,
    limits: SandboxLimits,
    on_output: OnOutput,
    cancel: threading.Event | None,
) -> RunResult:
    tail: list[str] = []
    threads = [
        threading.Thread(target=_pump, args=(proc.stdout, "stdout", on_output, tail), daemon=True),
        threading.Thread(target=_pump, args=(proc.stderr, "stderr", on_output, tail), daemon=True),
    ]
    for t in threads:
        t.start()
    start = time.monotonic()
    timed_out = canceled = False
    while proc.poll() is None:
        if time.monotonic() - start > limits.timeout_seconds:
            timed_out = True
        elif cancel is not None and cancel.is_set():
            canceled = True
        if timed_out or canceled:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            break
        time.sleep(0.05)
    proc.wait()
    for t in threads:
        t.join(timeout=5)
    return RunResult(
        exit_code=proc.returncode,
        timed_out=timed_out,
        canceled=canceled,
        duration_ms=int((time.monotonic() - start) * 1000),
        output_tail=tail,
    )


@functools.cache
def can_isolate_network() -> bool:
    """True when this process may create network namespaces (root, or CAP_SYS_ADMIN)."""
    if not hasattr(os, "unshare"):
        return False
    probe = subprocess.run(
        [sys.executable, "-c", "import os; os.unshare(os.CLONE_NEWNET)"], capture_output=True
    )
    return probe.returncode == 0


class LocalSandbox:
    name = "local"

    def __init__(self, isolate_network: bool | None = None, drop_privileges: bool | None = None):
        if isolate_network is None:
            isolate_network = can_isolate_network()
            if not isolate_network:
                logging.getLogger(__name__).warning(
                    "network namespaces unavailable: sandboxed runs keep host network access"
                )
        self.isolate_network = isolate_network
        self.drop_privileges = (os.geteuid() == 0) if drop_privileges is None else drop_privileges

    def _preexec(self, limits: SandboxLimits):
        def fn():
            os.setsid()  # own process group, so a timeout kills every child
            if self.isolate_network and not limits.network:
                os.unshare(os.CLONE_NEWNET)  # empty namespace: only a down loopback
            mb = 1024 * 1024
            resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
            resource.setrlimit(resource.RLIMIT_AS, (limits.memory_mb * mb,) * 2)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_size_mb * mb,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            if self.drop_privileges:
                os.setgroups([])
                os.setgid(NOBODY)
                os.setuid(NOBODY)
            # After the uid change so the count applies to the sandbox user only.
            resource.setrlimit(resource.RLIMIT_NPROC, (limits.max_processes,) * 2)

        return fn

    def run(self, cmd, workdir, limits, on_output, cancel=None, env=None) -> RunResult:
        workdir = Path(workdir).resolve()
        if self.drop_privileges:
            for root, dirs, files in os.walk(workdir):
                for n in [*dirs, *files]:
                    os.lchown(os.path.join(root, n), NOBODY, NOBODY)
            os.chown(workdir, NOBODY, NOBODY)
        base_env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(workdir / ".tmp"),  # caches stay out of the project
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "TMPDIR": str(workdir / ".tmp"),
        }
        (workdir / ".tmp").mkdir(exist_ok=True)
        if self.drop_privileges:
            os.chown(workdir / ".tmp", NOBODY, NOBODY)
        # Pass through the outbound proxy and CA bundle only when the run may use the network.
        if limits.network:
            for k in (
                "HTTPS_PROXY",
                "HTTP_PROXY",
                "NO_PROXY",
                "https_proxy",
                "http_proxy",
                "no_proxy",
                "SSL_CERT_FILE",
                "REQUESTS_CA_BUNDLE",
                "PIP_CERT",
                "NODE_EXTRA_CA_CERTS",
            ):
                if k in os.environ:
                    base_env[k] = os.environ[k]
        base_env.update(env or {})
        exe = shutil.which(cmd[0], path=base_env["PATH"]) or cmd[0]
        try:
            proc = subprocess.Popen(
                [exe, *cmd[1:]],
                cwd=workdir,
                env=base_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=self._preexec(limits),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return RunResult(exit_code=None, duration_ms=0, error=f"cannot start: {exc}")
        result = _supervise(proc, cmd[0], limits, on_output, cancel)
        if dir_size_mb(workdir) > limits.disk_mb:
            result.disk_exceeded = True
        return result


class DockerSandbox:
    name = "docker"

    def __init__(self, image: str = "python:3.13-slim", docker_bin: str = "docker"):
        self.image, self.docker_bin = image, docker_bin

    @staticmethod
    def available(docker_bin: str = "docker") -> bool:
        try:
            return (
                subprocess.run([docker_bin, "info"], capture_output=True, timeout=5).returncode == 0
            )
        except (OSError, subprocess.TimeoutExpired):
            return False

    def command(
        self,
        cmd: list[str],
        workdir: Path,
        limits: SandboxLimits,
        name: str,
        env: dict[str, str] | None = None,
    ) -> list[str]:
        args = [
            self.docker_bin,
            "run",
            "--rm",
            "--name",
            name,
            "--user",
            "10001:10001",
            "--network",
            "bridge" if limits.network else "none",
            "--cpus",
            "1",
            "--memory",
            f"{limits.memory_mb}m",
            "--memory-swap",
            f"{limits.memory_mb}m",
            "--pids-limit",
            str(limits.max_processes),
            "--ulimit",
            f"cpu={limits.cpu_seconds}",
            "--ulimit",
            f"fsize={limits.file_size_mb * 1024 * 1024}",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=256m",
            "-e",
            "HOME=/workspace",
            "-e",
            "TMPDIR=/tmp",
            "-v",
            f"{Path(workdir).resolve()}:/workspace:rw",
            "-w",
            "/workspace",
        ]
        for k, v in (env or {}).items():
            args += ["-e", f"{k}={v}"]
        return [*args, self.image, *cmd]

    def run(self, cmd, workdir, limits, on_output, cancel=None, env=None) -> RunResult:
        name = f"studio-run-{os.urandom(6).hex()}"
        os.chown(workdir, 10001, 10001) if os.geteuid() == 0 else None
        try:
            proc = subprocess.Popen(
                self.command(cmd, workdir, limits, name, env),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            return RunResult(exit_code=None, duration_ms=0, error=f"docker unavailable: {exc}")
        result = _supervise(proc, cmd[0], limits, on_output, cancel)
        if result.timed_out or result.canceled:
            subprocess.run([self.docker_bin, "rm", "-f", name], capture_output=True)
        if dir_size_mb(Path(workdir)) > limits.disk_mb:
            result.disk_exceeded = True
        return result


def default_sandbox(preferred: str = "auto") -> Sandbox:
    if preferred == "docker" or (preferred == "auto" and DockerSandbox.available()):
        return DockerSandbox()
    return LocalSandbox()
