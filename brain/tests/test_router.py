import pytest

from ash.audit import Audit
from ash.llm.client import Backend, LLMClient
from ash.memory.db import Database
from ash.router import PrivacyBlocked, Route, RouteRequest, Router, classify


def test_classify_private_vs_public():
    assert classify(RouteRequest()) is Route.CLOUD
    assert classify(RouteRequest(touches_memory=True)) is Route.LOCAL
    assert classify(RouteRequest(touches_vault=True)) is Route.LOCAL
    assert classify(RouteRequest(mentions_people=True)) is Route.LOCAL
    assert classify(RouteRequest(source="passive")) is Route.LOCAL
    assert classify(RouteRequest(purpose="extract")) is Route.LOCAL
    assert classify(RouteRequest(purpose="summarize")) is Route.CLOUD


def _router(groq=True, ollama=False, interim=False):
    db = Database(":memory:")
    return Router(LLMClient(), Audit(db),
                  groq=Backend("groq", "http://g", "m", "k") if groq else None,
                  ollama=Backend("ollama", "http://o", "m", is_local=True) if ollama else None,
                  interim_cloud=interim)


def test_private_never_goes_to_cloud_without_interim():
    r = _router(groq=True, ollama=True, interim=False)
    names = [d.backend.name for d in r.candidates(RouteRequest(touches_memory=True))]
    assert names == ["ollama"]


def test_private_blocked_without_local_or_interim():
    r = _router(groq=True, ollama=False, interim=False)
    with pytest.raises(PrivacyBlocked):
        r.candidates(RouteRequest(touches_memory=True))


def test_interim_allows_cloud_and_flags_it():
    r = _router(groq=True, ollama=False, interim=True)
    ds = r.candidates(RouteRequest(touches_memory=True))
    assert [(d.backend.name, d.interim_exception) for d in ds] == [("groq", True)]


def test_interim_prefers_local_when_present():
    r = _router(groq=True, ollama=True, interim=True)
    ds = r.candidates(RouteRequest(touches_memory=True))
    assert [d.backend.name for d in ds] == ["ollama", "groq"]


def test_public_falls_back_to_local():
    r = _router(groq=True, ollama=True)
    r.groq.mark_down(60)
    assert [d.backend.name for d in r.candidates(RouteRequest())] == ["ollama"]


async def test_complete_logs_interim_exception(ash, llm):
    llm.say("hi")
    await ash.router.complete(RouteRequest(purpose="extract"), [{"role": "user", "content": "x"}])
    assert ash.audit.count("interim_cloud") == 1


async def test_rate_limit_marks_backend_down(ash, llm):
    llm.status(429).status(429)
    with pytest.raises(Exception):
        await ash.router.complete(RouteRequest(), [{"role": "user", "content": "x"}])
    assert not ash.router.groq.available
