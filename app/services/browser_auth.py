"""Server-side Supabase requests and serialized browser session renewal."""

import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass, field

import httpx2
from fastapi import HTTPException
from sqlalchemy import text

ACCOUNT_AGE = 30 * 24 * 60 * 60
RECOVERY_AGE = 10 * 60
REFRESH_MARGIN = 60
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{43}")
FIND_SESSION = """
    SELECT user_id, email, encrypted_tokens, access_expires_at, expires_at
    FROM private.browser_sessions
    WHERE id_hash = :id AND purpose = :purpose
"""


def auth_error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={"code": code})


@dataclass(frozen=True)
class BrowserSession:
    user_id: str
    email: str
    expires_at: int
    access_token: str = field(repr=False)

    def public(self):
        return {"user": {"id": self.user_id, "email": self.email}, "expires_at": self.expires_at}


class BrowserAuth:
    def __init__(self, settings, store):
        self.url = str(settings.supabase_project_url).rstrip("/") + "/auth/v1"
        self.key = settings.supabase_publishable_key
        self.store = store

    def request(self, method, path, body=None, access_token=None):
        headers = {"apikey": self.key, "X-Supabase-Api-Version": "2024-01-01"}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        try:
            response = httpx2.request(
                method, self.url + path, headers=headers, json=body,
                timeout=8, follow_redirects=False,
            )
            data = response.json() if response.content else {}
        except (httpx2.HTTPError, ValueError):
            raise auth_error(503, "auth_unavailable") from None
        if not isinstance(data, dict) or response.is_redirect or response.status_code >= 500:
            raise auth_error(503, "auth_unavailable")
        if response.is_error:
            code = data.get("code") or data.get("error_code")
            if response.status_code == 429:
                raise auth_error(429, "rate_limit")
            if not isinstance(code, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", code):
                code = "auth_failed"
            raise auth_error(response.status_code, code)
        return data

    def _seal(self, tokens):
        return self.store.cipher.encrypt(json.dumps(tokens).encode()).decode()

    def _open(self, encrypted):
        return json.loads(self.store.cipher.decrypt(encrypted.encode()))

    @staticmethod
    def _tokens(result):
        try:
            tokens = {key: result[key] for key in ("access_token", "refresh_token")}
            expires_at = int(result.get("expires_at") or time.time() + int(result["expires_in"]))
            if not all(isinstance(token, str) and token for token in tokens.values()):
                raise ValueError
        except (KeyError, ValueError, TypeError, OverflowError):
            raise auth_error(503, "auth_unavailable") from None
        return tokens, expires_at

    def issue(self, result, purpose, previous_id=None):
        user = result.get("user") or {}
        if not user.get("email_confirmed_at") or user.get("is_anonymous"):
            raise auth_error(403, "email_not_confirmed")
        tokens, expires_at = self._tokens(result)
        session_id = secrets.token_urlsafe(32)
        now = int(time.time())
        lifetime = ACCOUNT_AGE if purpose == "account" else RECOVERY_AGE
        with self.store.db.begin() as conn:
            conn.execute(
                text("DELETE FROM private.browser_sessions WHERE expires_at <= :now"),
                {"now": now},
            )
            if previous_id and SESSION_ID.fullmatch(previous_id):
                self._delete(conn, {"id": self._hash(previous_id), "purpose": purpose})
            conn.execute(text("""
                INSERT INTO private.browser_sessions
                    (id_hash, user_id, email, purpose, encrypted_tokens,
                     access_expires_at, expires_at)
                VALUES (:id, :user, :email, :purpose, :tokens, :access_expiry, :expiry)
            """), {
                "id": self._hash(session_id), "user": user["id"], "email": user["email"],
                "purpose": purpose, "tokens": self._seal(tokens),
                "access_expiry": expires_at, "expiry": now + lifetime,
            })
        session = BrowserSession(user["id"], user["email"], expires_at, tokens["access_token"])
        return session_id, session

    @staticmethod
    def _hash(session_id):
        return hashlib.sha256(session_id.encode()).hexdigest()

    def session(self, session_id, rejected_expiry=None):
        if not session_id or not SESSION_ID.fullmatch(session_id):
            return None
        params = {"id": self._hash(session_id), "purpose": "account"}
        with self.store.db.begin() as conn:
            row = conn.execute(text(FIND_SESSION), params).mappings().one_or_none()
            if row is None:
                return None
            now = time.time()
            if (
                row["expires_at"] > now
                and row["access_expires_at"] > now + REFRESH_MARGIN
                and row["access_expires_at"] != rejected_expiry
            ):
                tokens = self._open(row["encrypted_tokens"])
                return BrowserSession(
                    str(row["user_id"]), row["email"], row["access_expires_at"],
                    tokens["access_token"],
                )
            # Re-read after locking because another request may have renewed the session.
            row = conn.execute(
                text(FIND_SESSION + " FOR UPDATE"), params
            ).mappings().one_or_none()
            if row is None:
                return None
            now = time.time()
            expiry = row["access_expires_at"]
            if row["expires_at"] <= now:
                self._delete(conn, params)
                return None
            tokens = self._open(row["encrypted_tokens"])
            if expiry <= now + REFRESH_MARGIN or expiry == rejected_expiry:
                try:
                    result = self.request(
                        "POST", "/token?grant_type=refresh_token",
                        {"refresh_token": tokens["refresh_token"]},
                    )
                except HTTPException as error:
                    if error.status_code not in (400, 401, 403):
                        raise
                    self._delete(conn, params)
                    return None
                tokens, expiry = self._tokens(result)
                conn.execute(text("""
                    UPDATE private.browser_sessions SET
                        encrypted_tokens = :tokens, access_expires_at = :expiry
                    WHERE id_hash = :id AND purpose = :purpose
                """), params | {"tokens": self._seal(tokens), "expiry": expiry})
            return BrowserSession(str(row["user_id"]), row["email"], expiry, tokens["access_token"])

    @staticmethod
    def _delete(conn, params):
        return conn.execute(text("""
            DELETE FROM private.browser_sessions WHERE id_hash = :id AND purpose = :purpose
            RETURNING encrypted_tokens
        """), params).scalar_one_or_none()

    def revoke(self, session_id):
        if not session_id or not SESSION_ID.fullmatch(session_id):
            return
        with self.store.db.begin() as conn:
            encrypted = self._delete(conn, {"id": self._hash(session_id), "purpose": "account"})
        if encrypted:
            self._revoke_upstream(self._open(encrypted)["access_token"])

    def _revoke_upstream(self, access_token):
        try:
            self.request("POST", "/logout?scope=local", access_token=access_token)
        except HTTPException:
            pass  # The app session has already been revoked.

    def reset_password(self, session_id, password):
        if not session_id or not SESSION_ID.fullmatch(session_id):
            return False
        params = {"id": self._hash(session_id), "purpose": "recovery"}
        with self.store.db.begin() as conn:
            encrypted = conn.execute(text("""
                SELECT encrypted_tokens FROM private.browser_sessions
                WHERE id_hash = :id AND purpose = :purpose
                    AND expires_at > :now AND access_expires_at > :now
                FOR UPDATE
            """), params | {"now": time.time()}).scalar_one_or_none()
            if encrypted is None:
                return False
            access_token = self._open(encrypted)["access_token"]
            try:
                self.request("PUT", "/user", {"password": password}, access_token)
            except HTTPException as error:
                if error.status_code != 401:
                    raise
                self._delete(conn, params)
                return False
            self._delete(conn, params)
        self._revoke_upstream(access_token)
        return True
