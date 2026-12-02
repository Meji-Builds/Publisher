import httpx
import pytest
from fastapi.testclient import TestClient

from ash.api.server import create_app
from ash.app import Ash
from ash.vault_auth import VaultAuth

H = {"Authorization": "Bearer test-token"}


@pytest.fixture
def client(settings, llm):
    ash = Ash(settings, llm_transport=httpx.MockTransport(llm.handler))
    with TestClient(create_app(ash=ash, run_scheduler=False)) as c:
        c.ash = ash
        yield c


def test_auth_required(client):
    assert client.get("/status").status_code == 401
    assert client.get("/status", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/health").status_code == 200


def test_chat(client, llm):
    llm.say("Hello Meji.")
    r = client.post("/chat", json={"text": "hi"}, headers=H)
    assert r.status_code == 200 and r.json()["text"] == "Hello Meji."


def test_passive_not_addressed_stays_quiet(client, llm):
    r = client.post("/heard", json={"text": "Tunde, pass the salt", "mode": "passive"}, headers=H)
    body = r.json()
    assert body["replied"] is False
    assert len(llm.requests) == 0


def test_passive_wake_word_replies(client, llm):
    llm.say("On it.")
    r = client.post("/heard", json={"text": "Ash, what's on today?", "mode": "passive"}, headers=H)
    assert r.json()["replied"] is True


def test_vault_flow(client):
    client.ash.memory.vault_add("Kemi is resigning", "Kemi", "direct:1")
    ch = client.post("/vault/challenge", headers=H).json()["challenge"]
    bad = client.post("/vault/unlock", json={"challenge": ch, "proof": "x"}, headers=H)
    assert bad.status_code == 403
    ch = client.post("/vault/challenge", headers=H).json()["challenge"]
    tok = client.post("/vault/unlock", json={"challenge": ch, "proof": VaultAuth.proof_for("device-secret", ch)},
                      headers=H).json()["token"]
    items = client.post("/vault/query", json={"token": tok, "query": "Kemi"}, headers=H).json()
    assert items[0]["text"] == "Kemi is resigning"
    again = client.post("/vault/query", json={"token": tok, "query": "Kemi"}, headers=H)
    assert again.status_code == 403


def test_contacts_sync_and_commitment_endpoints(client):
    r = client.post("/contacts", json=[{"name": "Ada Obi", "phones": ["+234800"]}], headers=H)
    assert r.json()["synced"] == 1
    rec = client.ash.memory.add_record("commitment", {"owner": "me", "what": "x"}, "direct:1", due_ts=1.0)
    r = client.post(f"/commitments/{rec.id}/snooze?hours=2", headers=H)
    assert r.status_code == 200 and r.json()["due_ts"] > 1.0
    r = client.post(f"/commitments/{rec.id}/status/done", headers=H)
    assert r.json()["status"] == "done"


def test_websocket_receives_notification(client):
    with client.websocket_connect("/ws?token=test-token") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.ash.hub.publish({"type": "notification", "notification": {"title": "t"}})
        assert ws.receive_json()["type"] == "notification"


def test_websocket_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=bad") as ws:
            ws.receive_json()


def test_pcm_endpoint_wraps_wav(client, monkeypatch):
    import base64

    seen = {}

    async def fake_transcribe(audio, filename, mode):
        seen["head"], seen["mode"] = audio[:4], mode
        return "Tunde, pass the salt", "groq"

    monkeypatch.setattr(client.ash.stt, "transcribe", fake_transcribe)
    pcm = base64.b64encode(b"\x00\x01" * 1600).decode()
    r = client.post("/audio/pcm", json={"pcm_b64": pcm, "mode": "passive"}, headers=H)
    assert r.status_code == 200
    assert seen == {"head": b"RIFF", "mode": "passive"}
    assert r.json()["replied"] is False
    assert client.post("/audio/pcm", json={"pcm_b64": "%%%"}, headers=H).status_code == 400
