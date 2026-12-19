"""End-to-end pipeline tests. Commands really run in the sandbox (venv, pip, pytest)."""

import io
import json
import threading
import time
import zipfile

import pytest
from sqlalchemy.orm import sessionmaker

from app.ai_gateway.router import Gateway
from app.execution.dispatch import get_dispatcher
from app.execution.engine import PipelineRunner
from app.execution.sandbox import LocalSandbox
from tests.conftest import register
from tests.fakes import FakeOpenAI
from tests.test_assistant import add_provider, admin  # noqa: F401  (fixture)

BROKEN = {
    "requirements.txt": "pytest==9.2.0\n",
    "mathx.py": "def double(x):\n    return x + 2\n",
    "test_mathx.py": (
        "from mathx import double\n\n\ndef test_double():\n    assert double(5) == 10\n"
    ),
}
FIX = json.dumps(
    {
        "explanation": "double must multiply",
        "files": [{"path": "mathx.py", "content": "def double(x):\n    return x * 2\n"}],
    }
)


@pytest.fixture
def runner_factory(engine, providers):
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def make():
        return PipelineRunner(
            factory,
            sandbox=LocalSandbox(),
            gateway_factory=lambda db: Gateway(
                db, transport_factory=lambda p: providers[p.slug].transport, sleep=lambda s: None
            ),
        )

    return make


@pytest.fixture
def sync_dispatch(client, runner_factory):
    client.app.dependency_overrides[get_dispatcher] = lambda: lambda tid: runner_factory().run(tid)


def new_project(client, user, name="Démo"):
    return client.post("/api/v1/projects", json={"name": name}, headers=user["headers"]).json()


def start(client, user, project, source):
    r = client.post(
        "/api/v1/execution/start",
        json={"project_id": project["id"], "source": source},
        headers=user["headers"],
    )
    assert r.status_code == 202, r.text
    return client.get(f"/api/v1/tasks/{r.json()['id']}", headers=user["headers"]).json()


def files(d):
    return [{"path": k, "content": v} for k, v in d.items()]


def test_template_pipeline_really_runs_and_delivers_verified_zip(client, sync_dispatch):
    u = register(client)
    proj = new_project(client, u, "Calculatrice")
    task = start(client, u, proj, {"type": "template", "template": "python_cli", "name": "calc"})
    assert task["status"] == "succeeded", task
    steps = {s["name"]: s for s in task["result"]["steps"]}
    assert steps["test"]["summary"]["passed"] == 3 and steps["test"]["summary"]["failed"] == 0
    assert steps["verify"]["status"] == "succeeded"

    logs = client.get(f"/api/v1/execution/logs?task_id={task['id']}", headers=u["headers"]).json()
    text = "\n".join(entry["message"] for entry in logs)
    assert "$ python3 -m venv .venv" in text and "3 passed" in text

    (art,) = client.get(f"/api/v1/projects/{proj['id']}/artifacts", headers=u["headers"]).json()
    assert art["verified"] and art["artifact_type"] == "source_zip"
    blob = client.get(f"/api/v1/files/{art['file_id']}", headers=u["headers"]).content
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert "calc/core.py" in names
    assert not any(n.startswith((".venv", ".cache", ".tmp")) for n in names)
    other = register(client)
    assert (
        client.get(f"/api/v1/files/{art['file_id']}", headers=other["headers"]).status_code == 404
    )


def test_failing_tests_are_repaired_by_ai(client, sync_dispatch, admin, providers):  # noqa: F811
    add_provider(client, admin, providers, "local", FakeOpenAI(reply=FIX))
    u = register(client)
    task = start(client, u, new_project(client, u), {"type": "files", "files": files(BROKEN)})
    assert task["status"] == "succeeded", task
    steps = {s["name"]: s for s in task["result"]["steps"]}
    assert steps["repair"]["files"] == ["mathx.py"] and steps["test"]["attempt"] == 2
    prompt = providers["local"].requests[-1]["messages"][-1]["content"]
    assert "assert 7 == 10" in prompt  # the real failing output was sent to the model


def test_without_ai_a_failure_is_reported_not_hidden(client, sync_dispatch):
    u = register(client)
    task = start(client, u, new_project(client, u), {"type": "files", "files": files(BROKEN)})
    assert task["status"] == "failed"
    assert "automatic repair unavailable" in task["error"]
    assert (
        client.get(f"/api/v1/projects/{task['project_id']}/artifacts", headers=u["headers"]).json()
        == []
    )


def test_repair_attempts_are_bounded(client, sync_dispatch, admin, providers):  # noqa: F811
    useless = json.dumps(
        {
            "explanation": "x",
            "files": [{"path": "mathx.py", "content": "def double(x):\n    return x + 3\n"}],
        }
    )
    add_provider(client, admin, providers, "local", FakeOpenAI(reply=useless))
    u = register(client)
    task = start(client, u, new_project(client, u), {"type": "files", "files": files(BROKEN)})
    assert task["status"] == "failed" and "after 2 repair attempt" in task["error"]


def test_repair_may_not_edit_tests(client, sync_dispatch, admin, providers):  # noqa: F811
    cheat = json.dumps(
        {
            "explanation": "x",
            "files": [{"path": "test_mathx.py", "content": "def test_double():\n    pass\n"}],
        }
    )
    add_provider(client, admin, providers, "local", FakeOpenAI(reply=cheat))
    u = register(client)
    task = start(client, u, new_project(client, u), {"type": "files", "files": files(BROKEN)})
    assert task["status"] == "failed" and "modify existing test" in task["error"]


def test_project_without_tests_is_not_marked_done(client, sync_dispatch):
    u = register(client)
    task = start(
        client,
        u,
        new_project(client, u),
        {"type": "files", "files": files({"main.py": "print('hi')\n"})},
    )
    assert task["status"] == "failed" and "no automated tests" in task["error"]


def test_ai_generated_project(client, sync_dispatch, admin, providers):  # noqa: F811
    generated = json.dumps(
        {
            "summary": "greeter",
            "files": [
                {"path": "requirements.txt", "content": "pytest==9.2.0\n"},
                {"path": "greet.py", "content": "def greet(n):\n    return f'Salut {n}'\n"},
                {
                    "path": "test_greet.py",
                    "content": "from greet import greet\n\n\ndef test_greet():\n"
                    "    assert greet('Faouzi') == 'Salut Faouzi'\n",
                },
            ],
        }
    )
    add_provider(client, admin, providers, "local", FakeOpenAI(reply=generated))
    u = register(client)
    task = start(
        client,
        u,
        new_project(client, u),
        {"type": "ai", "instruction": "Crée une fonction de salutation testée"},
    )
    assert task["status"] == "succeeded", task


def test_cancel_stops_a_running_task(client, runner_factory):
    threads = []

    def dispatch(tid):
        t = threading.Thread(target=runner_factory().run, args=(tid,))
        t.start()
        threads.append(t)

    client.app.dependency_overrides[get_dispatcher] = lambda: dispatch
    slow = dict(
        BROKEN, **{"test_mathx.py": "import time\n\n\ndef test_slow():\n    time.sleep(60)\n"}
    )
    u = register(client)
    task = start(client, u, new_project(client, u), {"type": "files", "files": files(slow)})
    for _ in range(300):
        t = client.get(f"/api/v1/tasks/{task['id']}", headers=u["headers"]).json()
        if any(
            s["name"] == "test" and s["status"] == "running"
            for s in (t["result"] or {}).get("steps", [])
        ):
            break
        time.sleep(0.1)
    began = time.monotonic()
    r = client.post("/api/v1/execution/stop", json={"task_id": task["id"]}, headers=u["headers"])
    assert r.status_code == 200
    threads[0].join(timeout=20)
    assert time.monotonic() - began < 10
    final = client.get(f"/api/v1/tasks/{task['id']}", headers=u["headers"]).json()
    assert final["status"] == "canceled"
    retry = client.post(f"/api/v1/tasks/{task['id']}/retry", headers=u["headers"])
    assert retry.status_code == 202
    client.post(f"/api/v1/tasks/{retry.json()['id']}/cancel", headers=u["headers"])
    for th in threads[1:]:
        th.join(timeout=20)


def test_task_stream_sse(client, sync_dispatch):
    u = register(client)
    task = start(
        client,
        u,
        new_project(client, u),
        {"type": "template", "template": "python_cli", "name": "calc"},
    )
    with client.stream("GET", f"/api/v1/tasks/{task['id']}/stream", headers=u["headers"]) as r:
        raw = "".join(r.iter_text())
    kinds = [b.split("\n", 1)[0] for b in raw.strip().split("\n\n")]
    assert "event: log" in kinds and kinds[-1] == "event: end"
    assert '"status": "succeeded"' in raw


def test_validation_and_isolation(client, sync_dispatch):
    u, other = register(client), register(client)
    proj = new_project(client, u)
    bad = client.post(
        "/api/v1/execution/start",
        json={"project_id": proj["id"], "source": {"type": "template", "template": "nope"}},
        headers=u["headers"],
    )
    assert bad.status_code == 422
    stolen = client.post(
        "/api/v1/execution/start",
        json={"project_id": proj["id"], "source": {"type": "template", "template": "python_cli"}},
        headers=other["headers"],
    )
    assert stolen.status_code == 404
