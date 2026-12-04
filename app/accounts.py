"""Supabase Auth and owner-scoped r?sum? operations using the caller's bearer token."""
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException

from . import config

TABLE = "/rest/v1/account_resumes"


def _request(method, path, token=None, **kw):
    headers = {"apikey": config.SUPABASE_PUBLISHABLE_KEY, "Prefer": "return=representation"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with httpx.Client(timeout=10) as client:
            response = client.request(method, config.SUPABASE_URL + path, headers=headers, **kw)
    except httpx.TransportError as exc:
        raise HTTPException(503, "Account service is unavailable.") from exc
    if response.status_code in (400, 401, 403) and path.startswith("/auth/"):
        raise HTTPException(401, "Sign-in failed or expired.")
    if response.status_code in (401, 403):
        raise HTTPException(401, "Sign in again to access your resume.")
    if response.status_code == 429:
        raise HTTPException(429, "Too many account requests. Try again shortly.")
    if response.status_code == 409:
        raise HTTPException(409, "Your resume changed during this request. Reload it and try again.")
    if response.is_error:
        raise HTTPException(503, "Account storage is unavailable.")
    return response.json() if response.content else None


def login(email, password):
    session = _request("POST", "/auth/v1/token", params={"grant_type": "password"},
                       json={"email": email, "password": password})
    if not (session.get("user") or {}).get("email_confirmed_at"):
        raise HTTPException(401, "Verify your email before signing in.")
    return {"access_token": session["access_token"]}


def signup(email, password):
    try:
        _request("POST", "/auth/v1/signup", json={"email": email, "password": password})
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        # Supabase can reject duplicate accounts. Keep the response independent of account existence.
    return {"message": "If registration is available for that email, check your inbox for a verification link."}


def identity(authorization):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 8192:
        raise HTTPException(401, "Sign in to continue.")
    user = _request("GET", "/auth/v1/user", token)
    if not (user or {}).get("email_confirmed_at"):
        raise HTTPException(401, "Verify your email before continuing.")
    try:
        owner = str(UUID(user["id"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(401, "Invalid account session.") from exc
    return token, owner


class AccountResume:
    def __init__(self, authorization):
        self.token, self.owner = identity(authorization)

    def read(self):
        rows = _request("GET", TABLE, self.token,
                        params={"user_id": f"eq.{self.owner}", "select": "profile,revision"})
        return rows[0] if rows else None

    def replace(self, profile, previous):
        data = {"profile": profile, "revision": str(uuid4())}
        if previous:
            rows = _request("PATCH", TABLE, self.token, json=data, params=self._where(previous))
        else:
            rows = _request("POST", TABLE, self.token, json=data | {"user_id": self.owner})
        if not rows:
            raise HTTPException(409, "Your resume changed during this request. Reload it and try again.")

    def delete(self):
        previous = self.read()
        if previous:
            rows = _request("DELETE", TABLE, self.token, params=self._where(previous))
            if not rows:
                raise HTTPException(409, "Your resume changed during this request. Reload it and try again.")

    def _where(self, previous):
        return {"user_id": f"eq.{self.owner}", "revision": f"eq.{previous['revision']}"}
