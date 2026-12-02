"""Send email through the Gmail API using an OAuth refresh token (see docs/CONNECT.md)."""

from __future__ import annotations

import base64
import time
from email.message import EmailMessage

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


class Gmail:
    def __init__(self, client_id: str, client_secret: str, refresh_token: str, sender: str,
                 http: httpx.AsyncClient | None = None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.sender = sender
        self._http = http or httpx.AsyncClient(timeout=20)
        self._token = ""
        self._expires = 0.0

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.refresh_token)

    async def _access_token(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        resp = await self._http.post(TOKEN_URL, data={
            "client_id": self.client_id, "client_secret": self.client_secret,
            "refresh_token": self.refresh_token, "grant_type": "refresh_token"})
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._expires = time.time() + float(data.get("expires_in", 3600))
        return self._token

    async def send(self, to: str, subject: str, body: str) -> str:
        msg = EmailMessage()
        msg["To"] = to
        if self.sender:
            msg["From"] = self.sender
        msg["Subject"] = subject
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        resp = await self._http.post(SEND_URL, json={"raw": raw},
                                     headers={"Authorization": f"Bearer {await self._access_token()}"})
        if resp.status_code >= 400:
            raise RuntimeError(f"Gmail refused the message ({resp.status_code})")
        return resp.json().get("id", "")
