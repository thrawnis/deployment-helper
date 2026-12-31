"""OpenID Connect single sign-on for the admin panel (Authelia, Authentik, Keycloak, ...)."""
from __future__ import annotations

import logging
import os
from typing import Callable

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

log = logging.getLogger("uvicorn.error")


def _env_list(name: str) -> set[str]:
    return {v.strip().lower() for v in os.getenv(name, "").split(",") if v.strip()}


class SSOConfig:
    def __init__(self) -> None:
        issuer = os.getenv("OIDC_ISSUER", "").strip().rstrip("/")
        self.metadata_url = (
            issuer
            if issuer.endswith("/.well-known/openid-configuration")
            else f"{issuer}/.well-known/openid-configuration"
        ) if issuer else ""
        self.client_id = os.getenv("OIDC_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("OIDC_CLIENT_SECRET", "").strip()
        self.redirect_uri = os.getenv("OIDC_REDIRECT_URI", "").strip()
        self.scopes = os.getenv("OIDC_SCOPES", "openid profile email groups").strip()
        self.provider_name = os.getenv("OIDC_PROVIDER_NAME", "").strip() or "SSO"
        self.allowed_users = _env_list("OIDC_ALLOWED_USERS")
        self.allowed_groups = _env_list("OIDC_ALLOWED_GROUPS")

    def missing(self) -> list[str]:
        required = {
            "OIDC_ISSUER": self.metadata_url,
            "OIDC_CLIENT_ID": self.client_id,
            "OIDC_CLIENT_SECRET": self.client_secret,
            "OIDC_REDIRECT_URI": self.redirect_uri,
            "OIDC_ALLOWED_USERS or OIDC_ALLOWED_GROUPS": self.allowed_users or self.allowed_groups,
        }
        return [name for name, value in required.items() if not value]

    @property
    def enabled(self) -> bool:
        return not self.missing()

    def is_allowed(self, claims: dict) -> bool:
        """Entries containing '@' match only the email, others only the username,
        so a user can't gain access by choosing an email address as their username."""
        email = str(claims.get("email") or "").lower()
        if claims.get("email_verified") is False:
            email = ""
        username = str(claims.get("preferred_username") or "").lower()
        for entry in self.allowed_users:
            if entry == (email if "@" in entry else username):
                return True
        groups = claims.get("groups") or []
        if isinstance(groups, str):
            groups = [groups]
        return bool(self.allowed_groups & {str(g).lower() for g in groups})


def build_router(config: SSOConfig, start_session: Callable[[Response, bool], None]) -> APIRouter:
    router = APIRouter()
    oauth = OAuth()
    oauth.register(
        "sso",
        client_id=config.client_id,
        client_secret=config.client_secret,
        server_metadata_url=config.metadata_url,
        client_kwargs={"scope": config.scopes, "code_challenge_method": "S256"},
    )

    def fail(code: str) -> RedirectResponse:
        return RedirectResponse(f"/?sso_error={code}#admin", status_code=303)

    @router.get("/api/admin/oidc/login")
    async def oidc_login(request: Request, remember: bool = True):
        if not config.enabled:
            raise HTTPException(404, "SSO is not configured")
        try:
            request.session["remember"] = remember
            return await oauth.sso.authorize_redirect(request, config.redirect_uri)
        except Exception as exc:
            log.warning("SSO login could not start: %r", exc)
            return fail("provider")

    @router.get("/api/admin/oidc/callback")
    async def oidc_callback(request: Request):
        if not config.enabled:
            raise HTTPException(404, "SSO is not configured")
        try:
            token = await oauth.sso.authorize_access_token(request)
            id_claims = dict(token.get("userinfo") or {})
            if not id_claims.get("sub"):
                raise ValueError("provider returned no verified ID token")
            # Some providers (Authelia included) only put email/groups in userinfo.
            userinfo = dict(await oauth.sso.userinfo(token=token))
            if userinfo.get("sub") != id_claims["sub"]:
                raise ValueError("userinfo subject does not match ID token")
        except Exception as exc:
            log.warning("SSO callback failed: %r", exc)
            return fail("failed")

        claims = {**id_claims, **userinfo}
        if not config.is_allowed(claims):
            log.warning(
                "SSO user not allowed: username=%r email=%r groups=%r",
                claims.get("preferred_username"), claims.get("email"), claims.get("groups"),
            )
            return fail("denied")

        response = RedirectResponse("/#admin", status_code=303)
        start_session(response, request.session.pop("remember", True))
        return response

    return router
