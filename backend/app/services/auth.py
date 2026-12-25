from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.core.config import Settings
from app.core.errors import ConflictError, ForbiddenError, UnauthorizedError
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    sha256_hex,
    verify_password,
)
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.repositories.users import UserRepository
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
    UserResponse,
)
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.services.profile import profile_to_response

STANDARD_USER_SCOPES = ["mcp", "commerce"]
EVAL_USER_SCOPES = ["mcp", "commerce"]


def user_to_response(user: User) -> UserResponse:
    profile_resp = profile_to_response(user.profile) if user.profile is not None else None
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
        profile=profile_resp,
    )


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        audit: AuditRepository,
        settings: Settings,
    ) -> None:
        self.users = users
        self.audit = audit
        self.settings = settings

    def _issue_token_pair(self, user: User) -> TokenResponse:
        now = datetime.now(timezone.utc)
        access_token = create_access_token(
            settings=self.settings,
            user_id=user.id,
            role=user.role,
            scopes=STANDARD_USER_SCOPES,
            now=now,
        )
        raw_refresh = generate_opaque_token(prefix="rt_", nbytes=32)
        expires_at = now + timedelta(days=self.settings.refresh_token_expire_days)
        self.users.create_refresh_token(
            user_id=user.id,
            token_hash=sha256_hex(raw_refresh),
            expires_at=expires_at,
        )
        return TokenResponse(
            access_token=access_token,
            refresh_token=raw_refresh,
            token_type="bearer",
            expires_in=self.settings.access_token_expire_minutes * 60,
            user=user_to_response(user),
        )

    def signup(
        self,
        *,
        payload: SignupRequest,
        ip_address: str | None = None,
    ) -> TokenResponse:
        existing = self.users.get_by_email(payload.email)
        if existing is not None:
            self.audit.record(
                source="rest",
                event_type="auth.signup",
                outcome="blocked",
                reason_code="EMAIL_ALREADY_EXISTS",
                ip_address=ip_address,
            )
            self.users.db.commit()
            raise ConflictError("EMAIL_ALREADY_EXISTS", "An account with this email already exists.")

        budget_paise = int(payload.budget) * 100 if payload.budget is not None else None
        user = self.users.create_user_with_profile(
            email=payload.email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name,
            role="user",
            diet=payload.diet.value,
            allergens=payload.allergens,
            city=payload.city,
            budget_paise=budget_paise,
            default_address=payload.default_address,
        )
        token_pair = self._issue_token_pair(user)
        self.audit.record(
            source="rest",
            event_type="auth.signup",
            outcome="allowed",
            user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip_address,
        )
        self.users.db.commit()
        return token_pair

    def login(
        self,
        *,
        payload: LoginRequest,
        ip_address: str | None = None,
    ) -> TokenResponse:
        user = self.users.get_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            self.audit.record(
                source="rest",
                event_type="auth.login",
                outcome="blocked",
                reason_code="INVALID_CREDENTIALS",
                ip_address=ip_address,
            )
            self.users.db.commit()
            raise UnauthorizedError("INVALID_CREDENTIALS", "Invalid email or password.")

        if not user.is_active:
            self.audit.record(
                source="rest",
                event_type="auth.login",
                outcome="blocked",
                user_id=user.id,
                reason_code="USER_INACTIVE",
                ip_address=ip_address,
            )
            self.users.db.commit()
            raise ForbiddenError("USER_INACTIVE", "This account is inactive.")

        token_pair = self._issue_token_pair(user)
        self.audit.record(
            source="rest",
            event_type="auth.login",
            outcome="allowed",
            user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip_address,
        )
        self.users.db.commit()
        return token_pair

    def refresh(
        self,
        *,
        payload: RefreshRequest,
        ip_address: str | None = None,
    ) -> TokenResponse:
        token_hash = sha256_hex(payload.refresh_token)
        record = self.users.get_refresh_token_by_hash(token_hash)
        now = datetime.now(timezone.utc)

        if record is None or record.revoked_at is not None or _as_utc(record.expires_at) <= now:
            reason = "INVALID_REFRESH_TOKEN"
            if record is not None and record.revoked_at is not None:
                # Replay of a revoked refresh token signals potential token theft:
                # revoke every active refresh token in the user's session family.
                self.users.revoke_all_user_refresh_tokens(record.user_id, now)
                reason = "REFRESH_TOKEN_REPLAY_DETECTED"
            self.audit.record(
                source="rest",
                event_type="auth.refresh",
                outcome="blocked",
                user_id=record.user_id if record else None,
                reason_code=reason,
                ip_address=ip_address,
            )
            self.users.db.commit()
            raise UnauthorizedError("INVALID_REFRESH_TOKEN", "Invalid or expired refresh token.")

        user = self.users.get_by_id(record.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("INVALID_REFRESH_TOKEN", "Account is unavailable.")

        # Rotate refresh token (revoke old token and link to replacement)
        new_raw = generate_opaque_token(prefix="rt_", nbytes=32)
        new_record = self.users.create_refresh_token(
            user_id=user.id,
            token_hash=sha256_hex(new_raw),
            expires_at=now + timedelta(days=self.settings.refresh_token_expire_days),
        )
        record.revoked_at = now
        record.replaced_by_id = new_record.id

        access_token = create_access_token(
            settings=self.settings,
            user_id=user.id,
            role=user.role,
            scopes=STANDARD_USER_SCOPES,
            now=now,
        )
        self.audit.record(
            source="rest",
            event_type="auth.refresh",
            outcome="allowed",
            user_id=user.id,
            ip_address=ip_address,
        )
        self.users.db.commit()
        return TokenResponse(
            access_token=access_token,
            refresh_token=new_raw,
            token_type="bearer",
            expires_in=self.settings.access_token_expire_minutes * 60,
            user=user_to_response(user),
        )

    def logout(
        self,
        *,
        user: User,
        refresh_token: str | None = None,
        ip_address: str | None = None,
    ) -> int:
        now = datetime.now(timezone.utc)
        revoked = 0
        if refresh_token:
            record = self.users.get_refresh_token_by_hash(sha256_hex(refresh_token))
            if record is not None and record.user_id == user.id and record.revoked_at is None:
                record.revoked_at = now
                revoked = 1
        else:
            revoked = self.users.revoke_all_user_refresh_tokens(user.id, now)

        self.audit.record(
            source="rest",
            event_type="auth.logout",
            outcome="allowed",
            user_id=user.id,
            ip_address=ip_address,
            details={"revoked_tokens": revoked},
        )
        self.users.db.commit()
        return revoked

    def issue_eval_token(
        self,
        *,
        payload: EvalTokenRequest,
        ip_address: str | None = None,
    ) -> EvalTokenResponse:
        if not self.settings.enable_eval_token_endpoint:
            self.audit.record(
                source="eval",
                event_type="eval.token_requested",
                outcome="blocked",
                reason_code="EVAL_ENDPOINT_DISABLED",
                ip_address=ip_address,
            )
            self.users.db.commit()
            raise ForbiddenError(
                "EVAL_ENDPOINT_DISABLED",
                "Evaluation token endpoint is disabled in this deployment.",
            )

        unique_id = uuid4().hex
        eval_email = f"eval-{unique_id}@eval.twiggy.local"
        random_password = secrets.token_urlsafe(32)
        budget_paise = int(payload.budget) * 100 if payload.budget is not None else None

        user = self.users.create_user_with_profile(
            email=eval_email,
            password_hash=hash_password(random_password),
            full_name=f"Eval User {unique_id[:8]}",
            role="eval",
            diet=payload.diet.value,
            allergens=payload.allergens,
            city=payload.city,
            budget_paise=budget_paise,
        )
        token = create_access_token(
            settings=self.settings,
            user_id=user.id,
            role="eval",
            scopes=EVAL_USER_SCOPES,
            expires_minutes=self.settings.eval_token_expire_minutes,
        )
        self.audit.record(
            source="eval",
            event_type="eval.token_issued",
            outcome="allowed",
            user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip_address,
            details={
                "diet": payload.diet.value,
                "city": payload.city,
                "allergens_count": len(payload.allergens),
                "has_budget": budget_paise is not None,
            },
        )
        self.users.db.commit()
        return EvalTokenResponse(token=token)
