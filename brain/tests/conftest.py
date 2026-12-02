import json
from collections import deque

import httpx
import pytest

from ash.app import Ash
from ash.config import Settings
from ash.memory.crypto import Crypto


class FakeLLM:
    """Scripted OpenAI-compatible backend. Queue replies with .say() / .call()."""

    def __init__(self):
        self.replies: deque = deque()
        self.requests: list[dict] = []

    def say(self, text: str):
        self.replies.append({"role": "assistant", "content": text})
        return self

    def call(self, name: str, **args):
        self.replies.append({"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_{len(self.replies)}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}]})
        return self

    def status(self, code: int):
        self.replies.append(code)
        return self

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        self.requests.append({"url": str(request.url), "body": body})
        if not self.replies:
            msg = {"role": "assistant", "content": "ok"}
        else:
            msg = self.replies.popleft()
        if isinstance(msg, int):
            return httpx.Response(msg, json={"error": "x"})
        return httpx.Response(200, json={"choices": [{"message": msg}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


@pytest.fixture
def llm():
    return FakeLLM()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        data_dir=tmp_path,
        master_key=Crypto.generate_key(),
        api_token="test-token",
        vault_device_secret="device-secret",
        groq_api_key="test",
        interim_cloud=True,
        vector_backend="keyword",
        briefing_time="",
        expo_push_enabled=False,
    )


@pytest.fixture
async def ash(settings, llm):
    a = Ash(settings, llm_transport=httpx.MockTransport(llm.handler))
    yield a
    await a.aclose()
