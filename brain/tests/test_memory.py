import time

import pytest

from ash.memory.crypto import Crypto, CryptoError


def test_encrypted_at_rest(ash):
    ash.memory.append("Tunde owes me 50k", "s")
    raw = ash.db.one("SELECT text_enc FROM buffer")["text_enc"]
    assert b"Tunde" not in raw
    rec = ash.memory.add_record("fact", {"text": "Bisi's birthday is 4 March"}, "direct:1")
    raw = ash.db.one("SELECT data_enc FROM records WHERE id=?", (rec.id,))["data_enc"]
    assert b"Bisi" not in raw


def test_wrong_key_fails():
    c1, c2 = Crypto(Crypto.generate_key()), Crypto(Crypto.generate_key())
    with pytest.raises(CryptoError):
        c2.decrypt(c1.encrypt("x"))


def test_buffer_purge_after_7_days(ash):
    ash.memory.append("old", "s", ts=time.time() - 8 * 86400)
    ash.memory.append("new", "s")
    assert ash.memory.purge_buffer(7) == 1
    assert [l.text for l in ash.memory.buffer_recent()] == ["new"]


def test_buffer_search(ash):
    ash.memory.append("she said the deadline moved to Friday", "s")
    ash.memory.append("lunch was fine", "s")
    hits = ash.memory.buffer_search("what did she say about the deadline")
    assert len(hits) == 1 and "deadline" in hits[0].text


def test_person_upsert_and_loose_find(ash):
    ash.memory.upsert_person("Tunde Bakare", "direct:1", relation="cofounder", phone="+2348000000000")
    ash.memory.upsert_person("tunde bakare", "direct:2", details=["likes jollof"])
    people = ash.memory.list_records("person")
    assert len(people) == 1
    assert people[0].data["details"] == ["likes jollof"]
    assert ash.memory.find_person("Tunde").id == people[0].id


def test_forget_cascades_from_buffer(ash):
    line = ash.memory.append("I promised Ada the slides by Friday", "s")
    c = ash.memory.add_record("commitment", {"owner": "me", "to": "Ada", "what": "slides"}, line.ref)
    f = ash.memory.add_record("fact", {"text": "Ada wants slides"}, line.ref)
    removed = ash.memory.forget(line.ref)
    assert removed == {"buffer": 1, "records": 2, "vault": 0}
    assert ash.memory.get_record(c.id) is None and ash.memory.get_record(f.id) is None


def test_forget_record_removes_source_line(ash):
    line = ash.memory.append("my PIN hint is the dog's name", "s")
    rec = ash.memory.add_record("fact", {"text": "PIN hint: dog's name"}, line.ref)
    ash.memory.forget(rec.ref)
    assert ash.memory.buffer_line(line.id) is None


def test_vaulting_removes_from_buffer_and_records(ash):
    line = ash.memory.append("Bisi is pregnant, don't tell anyone", "s")
    ash.memory.add_record("fact", {"text": "Bisi is pregnant"}, line.ref)
    ash.memory.vault_buffer_lines([line.id], said_by="Bisi")
    assert ash.memory.buffer_search("pregnant") == []
    assert ash.memory.search("pregnant") == []
    assert ash.memory.vault_search("pregnant")[0].said_by == "Bisi"


def test_record_search(ash):
    ash.memory.add_record("commitment", {"owner": "me", "to": "Ada", "what": "send the pitch deck"}, "direct:1")
    ash.memory.add_record("fact", {"text": "gym membership renews in June"}, "direct:2")
    hits = ash.memory.search("pitch deck for Ada")
    assert hits and hits[0].kind == "commitment"
