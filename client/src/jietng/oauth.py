"""JiETNG OAuth public client. Keep the verifier and tokens in the caller's private session."""

from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import urlencode, urlsplit

import httpx

_POST_RESOURCES = {'me/sync', 'me/import', 'recognition', 'notices/vote'}


class _OAuth:
    def __init__(self, issuer: str, client_id: str, redirect_uri: str, *, transport=None):
        self._transport = transport
        url = urlsplit(issuer)
        if (
            not url.hostname
            or url.username is not None
            or url.fragment
            or url.query
            or url.scheme != "https"
        ):
            raise ValueError("HTTPS issuer required")
        callback = urlsplit(redirect_uri)
        if callback.scheme != "https" or not callback.hostname:
            raise ValueError("HTTPS redirect URI required")
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self.redirect_uri = redirect_uri

    def authorize(self, scope: str = "profile records"):
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode(
            dict(
                response_type="code",
                client_id=self.client_id,
                redirect_uri=self.redirect_uri,
                scope=scope,
                state=state,
                code_challenge=proof,
                code_challenge_method="S256",
            )
        )
        web = "https://jietng.org" if self.issuer == "https://endpoint.jietng.org" else self.issuer
        return web + "/oauth/authorize?" + query, state, verifier

    def _post(self, path, **fields):
        return self._send("POST", "/oauth/" + path, data=dict(client_id=self.client_id, **fields), timeout=20)

    def exchange(self, code: str, state: str, expected_state: str, verifier: str):
        if (
            not state
            or not expected_state
            or not secrets.compare_digest(state.encode(), expected_state.encode())
        ):
            raise ValueError("Invalid OAuth state")
        return self._post(
            "token",
            grant_type="authorization_code",
            code=code,
            redirect_uri=self.redirect_uri,
            code_verifier=verifier,
        )

    def refresh(self, refresh_token: str):
        return self._post("token", grant_type="refresh_token", refresh_token=refresh_token)

    def revoke(self, token: str):
        return self._post("revoke", token=token)

    def request(
        self, token: str, resource: str = "me", *, params=None, body=None, image: bytes | None = None
    ):
        resource = resource.lstrip("/")
        if any(
            not segment or not segment.replace("-", "").replace("_", "").isalnum()
            for segment in resource.split("/")
        ):
            raise ValueError("Supply a resource path and pass query parameters separately")
        if image is not None and (resource != "recognition" or body is not None):
            raise ValueError("Use image only for recognition, without a JSON body")
        method = "POST" if resource in _POST_RESOURCES else "GET"
        if body is not None and method == "GET":
            raise ValueError("Use params for GET resources")
        payload = (
            {"files": {"image": ("image", image, "application/octet-stream")}}
            if image is not None
            else {"json": body}
        )
        return self._send(
            method,
            "/api/v3/" + resource,
            params=params,
            **payload,
            timeout=150,
            headers={"Authorization": "Bearer " + token},
        )

    @staticmethod
    def _decode(response):
        response.raise_for_status()
        if response.request.url.path.endswith("/oauth/revoke") or not response.content:
            return None
        mime = response.headers.get("content-type", "").lower()
        return response.content if mime.startswith(("image/", "application/xml")) else response.json()


class OAuthClient(_OAuth):
    """Synchronous OAuth and API requests."""

    def _send(self, method, path, **options):
        with httpx.Client(transport=self._transport) as client:
            return self._decode(client.request(method, self.issuer + path, **options))


class AsyncOAuthClient(_OAuth):
    """Same interface as OAuthClient. Await every operation except authorize()."""

    async def _send(self, method, path, **options):
        async with httpx.AsyncClient(transport=self._transport) as client:
            return self._decode(await client.request(method, self.issuer + path, **options))
