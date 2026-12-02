import time


async def test_plain_reply(ash, llm):
    llm.say("Morning. Nothing urgent.")
    r = await ash.orchestrator.turn("hi ash", "s")
    assert r.text == "Morning. Nothing urgent."
    # the user line and ASH's reply are both in the buffer
    assert [l.speaker for l in ash.memory.buffer_recent()] == ["owner", "ash"]


async def test_reminder_tool_round_trip(ash, llm):
    llm.call("create_reminder", what="call mum", due="2030-01-01T18:00").say("Done. I'll remind you.")
    r = await ash.orchestrator.turn("remind me to call mum on new year's day at 6pm", "s")
    assert r.tools_used == ["create_reminder"]
    recs = ash.memory.list_records("commitment")
    assert len(recs) == 1 and recs[0].data["what"] == "call mum" and recs[0].due_ts
    # tool output went back to the model
    assert llm.requests[1]["body"]["messages"][-1]["role"] == "tool"
    # the turn that wrote memory directly is not re-extracted
    assert ash.memory.buffer_unextracted() == []


async def test_memory_turns_are_flagged_interim(ash, llm):
    ash.memory.add_record("fact", {"text": "Ada's flight lands at 3pm"}, "direct:1")
    llm.say("3pm.")
    r = await ash.orchestrator.turn("when does Ada's flight land", "s")
    assert r.interim_cloud is True
    assert ash.audit.count("interim_cloud") == 1


async def test_forget_that_fast_path(ash, llm):
    llm.call("remember", text="locker code is 4412").say("Saved.")
    await ash.orchestrator.turn("remember my locker code is 4412", "s")
    assert len(ash.memory.list_records("fact")) == 1
    n_requests = len(llm.requests)
    r = await ash.orchestrator.turn("Ash, forget that", "s")
    assert r.text.startswith("Forgotten")
    assert ash.memory.list_records("fact") == []
    assert len(llm.requests) == n_requests  # no model call needed


async def test_keep_that_private_fast_path(ash, llm):
    llm.say("Noted.")
    await ash.orchestrator.turn("Kemi is planning to resign next month", "s")
    r = await ash.orchestrator.turn("keep that private", "s")
    assert "Locked" in r.text
    assert ash.memory.buffer_search("resign") == []
    assert len(ash.memory.vault_list()) == 1


async def test_sms_needs_confirmation(ash, llm):
    ash.memory.upsert_person("Tunde", "contacts", phone="+2348011111111")
    llm.call("send_sms", to="Tunde", body="Running 10 mins late").say("Drafted, check your phone.")
    r = await ash.orchestrator.turn("text Tunde I'm running 10 mins late", "s")
    assert len(r.actions) == 1
    a = r.actions[0]
    assert a["kind"] == "send_sms" and a["status"] == "pending"
    assert a["payload"]["number"] == "+2348011111111"
    confirmed = await ash.actions.confirm(a["id"])
    assert confirmed["status"] == "confirmed"
    assert ash.actions.report(a["id"], True)["status"] == "done"


async def test_ambiguous_recipient_is_refused(ash, llm):
    ash.memory.upsert_person("Tunde Bakare", "contacts", phone="+1")
    ash.memory.upsert_person("Tunde Ola", "contacts", phone="+2")
    llm.call("send_sms", to="Tunde", body="hi").say("Which Tunde?")
    r = await ash.orchestrator.turn("text tunde hi", "s")
    assert r.actions == []
    tool_msg = llm.requests[1]["body"]["messages"][-1]["content"]
    assert "more than one match" in tool_msg


async def test_no_backend_keeps_words(ash, llm):
    llm.status(500).status(500)
    r = await ash.orchestrator.turn("remember to buy fuel", "s")
    assert "can't reach" in r.text
    assert any("fuel" in l.text for l in ash.memory.buffer_recent())


async def test_follow_up_window_set(ash, llm):
    llm.say("Sure.")
    await ash.orchestrator.turn("hello", "s")
    assert ash.sessions.get("s").follow_up_until > time.time()
