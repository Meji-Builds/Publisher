import json
import time
from datetime import datetime

from ash.vault_auth import VaultAuth


async def test_extractor_creates_linked_records(ash, llm):
    l1 = ash.memory.append("Tunde said he'll send the contract by Friday", "s", "passive", "heard")
    l2 = ash.memory.append("Ada is my cofounder, she loves jollof", "s", "passive", "heard")
    llm.say(json.dumps({
        "people": [{"name": "Ada", "relation": "cofounder", "details": ["loves jollof"], "line": l2.id}],
        "commitments": [{"owner": "Tunde", "to": "me", "what": "send the contract", "due": "2030-01-04T17:00",
                         "line": l1.id}],
        "events": [], "facts": [], "secrets": []}))
    res = await ash.extractor.run()
    assert res.commitments == 1 and res.people >= 1
    c = ash.memory.list_records("commitment")[0]
    assert c.source_ref == l1.ref
    assert {p.data["name"] for p in ash.memory.list_records("person")} == {"Ada", "Tunde"}
    assert ash.memory.buffer_unextracted() == []


async def test_extractor_vaults_secrets_and_drops_copies(ash, llm):
    l1 = ash.memory.append("Between us, I'm interviewing at another company", "s", "passive", "heard")
    llm.say(json.dumps({"people": [], "commitments": [], "events": [],
                        "facts": [{"text": "interviewing elsewhere", "line": l1.id}],
                        "secrets": [{"lines": [l1.id], "said_by": "Kemi"}]}))
    res = await ash.extractor.run()
    assert res.secrets == 1 and res.facts == 0
    assert ash.memory.search("interviewing") == []
    assert ash.memory.vault_list()[0].said_by == "Kemi"


async def test_secret_cue_backstop_when_model_down(ash, llm):
    ash.memory.append("my salary is 2 million", "s", "passive", "heard")
    ash.memory.append("don't tell anyone", "s", "passive", "heard")
    llm.status(500).status(500)
    res = await ash.extractor.run()
    assert res.errors and res.secrets == 2
    assert ash.memory.buffer_search("salary") == []


async def test_extractor_skips_duplicate_commitments(ash, llm):
    ash.memory.add_record("commitment", {"owner": "me", "to": "Ada", "what": "send the pitch deck"}, "direct:x")
    l1 = ash.memory.append("I need to send Ada the pitch deck", "s", "passive", "heard")
    llm.say(json.dumps({"commitments": [{"owner": "me", "to": "Ada", "what": "send the pitch deck",
                                         "line": l1.id}]}))
    res = await ash.extractor.run()
    assert res.skipped_duplicates == 1
    assert len(ash.memory.list_records("commitment")) == 1


async def test_scheduler_lead_then_due(ash):
    now = time.time()
    rec = ash.memory.add_record("commitment", {"owner": "me", "what": "pay rent"}, "direct:1", due_ts=now + 3600)
    sent = await ash.scheduler.check_commitments(now)
    assert len(sent) == 1 and sent[0]["kind"] == "commitment_lead"
    assert await ash.scheduler.check_commitments(now + 60) == []
    sent = await ash.scheduler.check_commitments(now + 3700)
    assert sent[0]["kind"] == "commitment_due"
    assert ash.memory.get_record(rec.id).notify_state == {"lead", "free", "due"}


async def test_scheduler_free_nudge_earlier(ash):
    now = time.time()
    ash.memory.add_record("commitment", {"owner": "me", "what": "renew licence"}, "direct:1",
                          due_ts=now + 2 * 86400)
    ash.scheduler.record_activity(screen_on=True, in_call=False, idle=True)
    sent = await ash.scheduler.check_commitments(now)
    assert sent and sent[0]["kind"] == "commitment_free"


async def test_not_free_while_talking_or_in_call(ash):
    ash.memory.append("talking", "s")
    assert ash.scheduler.is_free()[0] is False
    ash.db.execute("UPDATE buffer SET ts=?", (time.time() - 600,))
    assert ash.scheduler.is_free()[0] is True
    ash.scheduler.record_activity(screen_on=True, in_call=True, idle=False)
    assert ash.scheduler.is_free() == (False, "in a call")


async def test_people_review_flags_then_expires(ash):
    p = ash.memory.upsert_person("Old Friend", "direct:1")
    ash.memory.update_record(p.id, last_mentioned=time.time() - 91 * 86400)
    r = await ash.scheduler.review_people()
    assert r["flagged"] == 1
    r = await ash.scheduler.review_people(now=time.time() + 15 * 86400)
    assert r["expired"] == 1 and ash.memory.get_record(p.id) is None


async def test_briefing_once_per_day(ash):
    ash.settings.briefing_time = "07:00"
    t = datetime(2030, 1, 1, 8, 0, tzinfo=ash.tz)
    assert await ash.scheduler.maybe_briefing(t)
    assert await ash.scheduler.maybe_briefing(t) is None


def test_vault_token_single_use(ash):
    va: VaultAuth = ash.vault_auth
    ch = va.challenge()
    token = va.unlock(ch, VaultAuth.proof_for("device-secret", ch))
    va.redeem(token)
    import pytest
    from ash.vault_auth import VaultAuthError
    with pytest.raises(VaultAuthError):
        va.redeem(token)
    with pytest.raises(VaultAuthError):
        va.unlock(ch, VaultAuth.proof_for("device-secret", ch))  # challenge reused
    ch2 = va.challenge()
    with pytest.raises(VaultAuthError):
        va.unlock(ch2, VaultAuth.proof_for("wrong", ch2))


async def test_backup_keeps_last_seven(ash):
    import sqlite3
    folder = ash.settings.data_dir / "backups"
    folder.mkdir()
    for i in range(9):
        (folder / f"ash-2020010{i}-0000.db").write_bytes(b"")
    dest = ash.scheduler.backup()
    files = sorted(folder.glob("ash-*.db"))
    assert len(files) == 7 and dest in files
    assert sqlite3.connect(dest).execute("SELECT COUNT(*) FROM records").fetchone()[0] == 0
