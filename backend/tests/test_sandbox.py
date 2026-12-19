import os
import threading
import time

import pytest

from app.execution.sandbox import DockerSandbox, LocalSandbox, SandboxLimits, can_isolate_network
from app.execution.workspace import UnsafePath, Workspace, safe_relpath

linux_only = pytest.mark.skipif(not can_isolate_network(), reason="needs network namespaces")


def run(cmd, tmp_path, **limits):
    out = []
    r = LocalSandbox().run(
        cmd, tmp_path, SandboxLimits(**limits), lambda _s, line: out.append(line)
    )
    return r, out


def test_runs_command_and_captures_output(tmp_path):
    r, out = run(["python3", "-c", "print('bonjour'); import sys; sys.exit(3)"], tmp_path)
    assert out == ["bonjour"] and r.exit_code == 3 and not r.ok


@linux_only
@pytest.mark.skipif(os.geteuid() != 0, reason="privilege drop needs root")
def test_runs_as_unprivileged_user(tmp_path):
    _, out = run(["python3", "-c", "import os; print(os.getuid())"], tmp_path)
    assert out == ["65534"]


@linux_only
def test_network_is_cut_by_default(tmp_path):
    code = "import socket; socket.create_connection(('1.1.1.1', 443), timeout=2)"
    r, out = run(["python3", "-c", code], tmp_path)
    assert not r.ok and any("unreachable" in line.lower() for line in out)


def test_timeout_kills_process_tree(tmp_path):
    r, _ = run(["sh", "-c", "sleep 30 & sleep 30"], tmp_path, timeout_seconds=1)
    assert r.timed_out and r.duration_ms < 5000


def test_memory_limit(tmp_path):
    r, out = run(["python3", "-c", "b = bytearray(800 * 1024 * 1024)"], tmp_path, memory_mb=256)
    assert not r.ok and "MemoryError" in out[-1]


def test_file_size_and_disk_limits(tmp_path):
    r, _ = run(
        ["python3", "-c", "open('big','wb').write(b'0' * 3 * 1024 * 1024)"],
        tmp_path,
        file_size_mb=1,
    )
    assert not r.ok
    r, _ = run(
        ["python3", "-c", "open('d','wb').write(b'0' * 3 * 1024 * 1024)"], tmp_path, disk_mb=1
    )
    assert r.disk_exceeded and not r.ok


def test_environment_is_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_JWT_SECRET", "top-secret")
    _, out = run(
        ["python3", "-c", "import os; print(os.environ.get('STUDIO_JWT_SECRET'))"], tmp_path
    )
    assert out == ["None"]


def test_cancel(tmp_path):
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    t = time.monotonic()
    r = LocalSandbox().run(
        ["sleep", "30"], tmp_path, SandboxLimits(), lambda _s, _line: None, cancel
    )
    assert r.canceled and time.monotonic() - t < 5


def test_docker_command_is_locked_down(tmp_path):
    cmd = DockerSandbox().command(["pytest"], tmp_path, SandboxLimits(), "n")
    s = " ".join(cmd)
    for flag in [
        "--network none",
        "--user 10001:10001",
        "--cap-drop ALL",
        "--read-only",
        "no-new-privileges:true",
        "--pids-limit 256",
        "--memory 2048m",
    ]:
        assert flag in s
    assert "docker.sock" not in s
    assert "--network bridge" in " ".join(
        DockerSandbox().command(["pip"], tmp_path, SandboxLimits(network=True), "n")
    )


def test_workspace_rejects_path_traversal(tmp_path):
    ws = Workspace("p1")
    for bad in ["../x", "/etc/passwd", "a/../../b", "C:/win", "a\x00b", ""]:
        with pytest.raises(UnsafePath):
            ws.write(bad, "x")
    os.symlink("/etc", ws.root / "link")
    with pytest.raises(UnsafePath):
        ws.write("link/passwd", "x")
    assert str(safe_relpath("src/app.py")) == "src/app.py"


def test_workspace_zip_excludes_virtualenv():
    ws = Workspace("p2")
    ws.reset()
    ws.write("a.py", "print(1)")
    ws.write(".venv/lib/x.py", "junk")
    import io
    import zipfile

    assert zipfile.ZipFile(io.BytesIO(ws.zip_bytes())).namelist() == ["a.py"]
