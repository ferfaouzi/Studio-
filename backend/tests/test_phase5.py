"""Phase 5: attachments, regenerate/edit, export, search, memory, context, language."""

import base64
import json
import zlib

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.services import language
from tests.conftest import register
from tests.fakes import FakeAnthropic, FakeOpenAI
from tests.test_assistant import add_provider, sse_events

A = "/api/v1/assistant"


def make_pdf(body: str) -> bytes:
    stream = f"BT /F1 18 Tf 50 700 Td ({body}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1,
        xref,
    )
    return bytes(out)


def make_png() -> bytes:
    def chunk(kind, data):
        c = kind + data
        return len(data).to_bytes(4, "big") + c + zlib.crc32(c).to_bytes(4, "big")

    ihdr = (1).to_bytes(4, "big") * 2 + bytes([8, 2, 0, 0, 0])
    raw = zlib.compress(b"\x00\x10\xb9\x81")  # one emerald pixel
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


@pytest.fixture(autouse=True)
def _storage(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "storage_root", str(tmp_path / "store"))


def upload(client, g, name, data):
    return client.post("/api/v1/files/upload", files={"file": (name, data)}, headers=g["headers"])


def stream(client, g, url, body):
    with client.stream("POST", url, json=body, headers=g["headers"]) as r:
        assert r.status_code == 200, r.read()
        return sse_events("".join(r.iter_text()))


# -- uploads ------------------------------------------------------------------------
def test_upload_validates_by_content(client):
    g = register(client)
    r = upload(client, g, "photo.txt", make_png())  # extension lies; bytes decide
    assert r.status_code == 201, r.text
    assert r.json()["mime_type"] == "image/png" and r.json()["scan_status"] == "not_scanned"
    assert upload(client, g, "doc.pdf", make_pdf("Bonjour PDF")).json()["mime_type"] == (
        "application/pdf"
    )
    assert upload(client, g, "notes.md", "# Titre\nété".encode()).json()["mime_type"] == (
        "text/markdown"
    )
    assert upload(client, g, "app.exe", b"MZ\x90\x00\x03\x00\x00\x00").status_code == 415
    assert upload(client, g, "bad.pdf", b"%PDF-1.4 garbage").status_code == 415
    assert upload(client, g, "empty.txt", b"").status_code == 415


def test_upload_size_limit(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 2048)
    g = register(client)
    assert upload(client, g, "big.txt", b"a" * 4096).status_code == 413


def test_image_attachment_goes_to_vision_model(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(reply="Un pixel vert."))
    g = register(client)
    fid = upload(client, g, "p.png", make_png()).json()["id"]
    r = client.post(
        f"{A}/chat",
        json={"message": "Que vois-tu ?", "attachments": [fid]},
        headers=g["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["user_message"]["attachments"][0]["name"] == "p.png"
    content = providers["anthropic"].requests[-1]["body"]["messages"][-1]["content"]
    assert content[0]["type"] == "image"
    assert base64.b64decode(content[0]["source"]["data"]) == make_png()
    assert content[-1] == {"type": "text", "text": "Que vois-tu ?"}


def test_image_needs_a_vision_model(client, admin, providers):
    add_provider(client, admin, providers, "ollama", FakeOpenAI())  # text-only local model
    g = register(client)
    fid = upload(client, g, "p.png", make_png()).json()["id"]
    r = client.post(f"{A}/chat", json={"attachments": [fid]}, headers=g["headers"])
    assert r.status_code == 503
    assert "vision" in r.json()["detail"]["message"]


def test_pdf_native_for_claude_and_text_for_local(client, admin, providers):
    add_provider(client, admin, providers, "ollama", FakeOpenAI(reply="Résumé."))
    g = register(client)
    fid = upload(client, g, "rapport.pdf", make_pdf("Pression 4 bars")).json()["id"]
    r = client.post(
        f"{A}/chat", json={"message": "Résume", "attachments": [fid]}, headers=g["headers"]
    )
    assert r.status_code == 200, r.text
    sent = providers["ollama"].requests[-1]["messages"][-1]["content"]
    assert isinstance(sent, str) and "Pression 4 bars" in sent and "rapport.pdf" in sent

    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    mid = next(
        m["id"]
        for m in client.get("/api/v1/models", headers=g["headers"]).json()
        if m["key"] == "claude-opus-5-5"
    )
    r = client.post(
        f"{A}/chat",
        json={"message": "Résume", "attachments": [fid], "model_id": mid},
        headers=g["headers"],
    )
    block = providers["anthropic"].requests[-1]["body"]["messages"][-1]["content"][0]
    assert block["type"] == "document" and block["source"]["media_type"] == "application/pdf"


def test_cannot_attach_someone_elses_file(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    owner, thief = register(client), register(client)
    fid = upload(client, owner, "p.png", make_png()).json()["id"]
    r = client.post(f"{A}/chat", json={"attachments": [fid]}, headers=thief["headers"])
    assert r.status_code == 404
    assert client.get(f"/api/v1/files/{fid}/meta", headers=thief["headers"]).status_code == 404
    assert client.post(
        f"{A}/chat", json={"message": " "}, headers=owner["headers"]
    ).status_code == (422)


# -- regenerate / edit --------------------------------------------------------------
def test_regenerate_keeps_old_answer_inactive(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(reply="Première"))
    g = register(client)
    cid = client.post(f"{A}/chat", json={"message": "Salut"}, headers=g["headers"]).json()[
        "conversation_id"
    ]
    providers["anthropic"].reply = "Deuxième"
    ev = stream(client, g, f"{A}/conversations/{cid}/regenerate", {})
    assert "".join(d["text"] for n, d in ev if n == "delta") == "Deuxième"
    sent = providers["anthropic"].requests[-1]["body"]["messages"]
    assert [m["role"] for m in sent] == ["user"]  # the old answer is not sent back

    conv = client.get(f"{A}/conversations/{cid}", headers=g["headers"]).json()
    assert [m["content"] for m in conv["messages"]] == ["Salut", "Deuxième"]
    full = client.get(f"{A}/conversations/{cid}?include_inactive=true", headers=g["headers"]).json()
    assert [(m["content"], m["is_active"]) for m in full["messages"]] == [
        ("Salut", True),
        ("Première", False),
        ("Deuxième", True),
    ]


def test_edit_message_branches(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(reply="OK"))
    g = register(client)
    first = client.post(f"{A}/chat", json={"message": "2+2 ?"}, headers=g["headers"]).json()
    cid = first["conversation_id"]
    client.post(
        f"{A}/chat", json={"message": "Et 3+3 ?", "conversation_id": cid}, headers=g["headers"]
    )
    ev = stream(client, g, f"{A}/messages/{first['user_message']['id']}/edit", {"message": "2+3 ?"})
    assert ev[-1][0] == "done"
    sent = providers["anthropic"].requests[-1]["body"]["messages"]
    assert sent == [{"role": "user", "content": "2+3 ?"}]
    msgs = client.get(f"{A}/conversations/{cid}", headers=g["headers"]).json()["messages"]
    assert [m["content"] for m in msgs] == ["2+3 ?", "OK"]
    assert msgs[0]["parent_id"] == first["user_message"]["id"]
    # an inactive message, or an assistant message, cannot be edited
    r = client.post(
        f"{A}/messages/{first['user_message']['id']}/edit",
        json={"message": "x"},
        headers=g["headers"],
    )
    assert r.status_code == 409
    other = register(client)
    r = client.post(
        f"{A}/messages/{msgs[0]['id']}/edit", json={"message": "x"}, headers=other["headers"]
    )
    assert r.status_code == 404


# -- export / search / patch --------------------------------------------------------
def test_export_search_rename_archive(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(reply="Réponse 100% sûre"))
    g, other = register(client), register(client)
    cid = client.post(
        f"{A}/chat", json={"message": "Question moteur"}, headers=g["headers"]
    ).json()["conversation_id"]
    client.post(f"{A}/chat", json={"message": "moteur secret"}, headers=other["headers"])

    md = client.get(f"{A}/conversations/{cid}/export", headers=g["headers"])
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "## Vous" in md.text and "Réponse 100% sûre" in md.text
    js = client.get(f"{A}/conversations/{cid}/export?format=json", headers=g["headers"]).json()
    assert [m["role"] for m in js["messages"]] == ["user", "assistant"]

    hits = client.get(f"{A}/search?q=moteur", headers=g["headers"]).json()
    assert hits["total"] == 1 and "moteur" in hits["items"][0]["snippet"]
    assert client.get(f"{A}/search?q=100%25", headers=g["headers"]).json()["total"] == 1
    assert client.get(f"{A}/search?q=0%25%20s", headers=g["headers"]).json()["total"] == 1
    assert client.get(f"{A}/search?q=%25%25", headers=g["headers"]).json()["total"] == 0

    r = client.patch(f"{A}/conversations/{cid}", json={"title": "Diagnostic"}, headers=g["headers"])
    assert r.json()["title"] == "Diagnostic"
    client.patch(f"{A}/conversations/{cid}", json={"is_archived": True}, headers=g["headers"])
    assert client.get(f"{A}/conversations", headers=g["headers"]).json()["total"] == 0
    assert client.get(f"{A}/conversations?archived=true", headers=g["headers"]).json()["total"] == 1
    assert (
        client.patch(
            f"{A}/conversations/{cid}", json={"title": "x"}, headers=other["headers"]
        ).status_code
        == 404
    )


# -- memory -------------------------------------------------------------------------
def test_user_controlled_memory_reaches_the_model(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    g, other = register(client), register(client)
    m = client.post(
        "/api/v1/memories", json={"content": "Je m'appelle Faouzi"}, headers=g["headers"]
    )
    assert m.status_code == 201, m.text
    off = client.post(
        "/api/v1/memories", json={"content": "J'aime le bleu"}, headers=g["headers"]
    ).json()
    client.patch(f"/api/v1/memories/{off['id']}", json={"enabled": False}, headers=g["headers"])
    client.post(f"{A}/chat", json={"message": "Comment je m'appelle ?"}, headers=g["headers"])
    system = providers["anthropic"].requests[-1]["body"]["system"]
    assert "Je m'appelle Faouzi" in system and "bleu" not in system

    assert client.get("/api/v1/memories", headers=other["headers"]).json() == []
    assert (
        client.delete(f"/api/v1/memories/{off['id']}", headers=other["headers"]).status_code == 404
    )
    assert client.delete(f"/api/v1/memories/{off['id']}", headers=g["headers"]).status_code == 204
    assert len(client.get("/api/v1/memories", headers=g["headers"]).json()) == 1
    bad = client.post(
        "/api/v1/memories", json={"content": "x", "scope": "project"}, headers=g["headers"]
    )
    assert bad.status_code == 422


def test_project_memory_only_in_that_project(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    g = register(client)
    pid = client.post("/api/v1/projects", json={"name": "Garage"}, headers=g["headers"]).json()[
        "id"
    ]
    client.post(
        "/api/v1/memories",
        json={"content": "Moteur diesel 1.9", "scope": "project", "project_id": pid},
        headers=g["headers"],
    )
    client.post(f"{A}/chat", json={"message": "Bonjour"}, headers=g["headers"])
    assert "diesel" not in providers["anthropic"].requests[-1]["body"]["system"]
    client.post(f"{A}/chat", json={"message": "Bonjour", "project_id": pid}, headers=g["headers"])
    assert "diesel" in providers["anthropic"].requests[-1]["body"]["system"]


# -- context / language -------------------------------------------------------------
def test_context_budget_drops_oldest_turns(client, admin, providers, monkeypatch):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(reply="ok"))
    g = register(client)
    cid = None
    for i in range(3):
        r = client.post(
            f"{A}/chat",
            json={"message": f"{i} " + "x" * 4000, "conversation_id": cid},
            headers=g["headers"],
        ).json()
        cid = r["conversation_id"]
    monkeypatch.setattr(get_settings(), "assistant_context_tokens", 2_500)
    r = client.post(
        f"{A}/chat", json={"message": "dernier", "conversation_id": cid}, headers=g["headers"]
    ).json()
    sent = providers["anthropic"].requests[-1]["body"]["messages"]
    assert sent[-1]["content"] == "dernier" and sent[0]["role"] == "user"
    assert len(sent) < 7 and r["reply"]["meta"]["context_dropped"] > 0


@pytest.mark.parametrize(
    "text,lang",
    [
        ("chnowa a7wel el karhba, famma mochkla fel moteur", "aeb"),
        ("شنوة نعمل باش نصلح الكرهبة؟ برشا مشاكل", "aeb"),
        ("ما هي عاصمة فرنسا؟", "ar"),
        ("Bonjour, comment je peux réparer le moteur ?", "fr"),
        ("How do I fix the engine please?", "en"),
        ("12345", None),
    ],
)
def test_language_detection(text, lang):
    assert language.detect(text) == lang


def test_tunisian_reply_instruction(client, admin, providers, engine):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    g = register(client)
    client.post(
        f"{A}/chat", json={"message": "3aslema, chnowa a7walek? n7eb nsal"}, headers=g["headers"]
    )
    assert "Tunisian Arabic" in providers["anthropic"].requests[-1]["body"]["system"]
    with engine.connect() as c:
        assert c.execute(text("select language from conversations")).scalar() == "aeb"


def test_stream_meta_reports_language(client, admin, providers):
    add_provider(client, admin, providers, "ollama", FakeOpenAI(reply="Hello"))
    g = register(client)
    ev = stream(client, g, f"{A}/stream", {"message": "What is the weather like?"})
    assert ev[0][1]["language"] == "en" and json.dumps(ev)
