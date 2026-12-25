from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.models.user import RefreshToken, User, UserProfile


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, user_id: UUID) -> User | None:
        stmt = (
            select(User)
            .options(joinedload(User.profile))
            .where(User.id == user_id)
        )
        return self.db.execute(stmt).unique().scalar_one_or_none()

    def get_by_email(self, email: str) -> User | None:
        stmt = (
            select(User)
            .options(joinedload(User.profile))
            .where(User.email == email.strip().lower())
        )
        return self.db.execute(stmt).unique().scalar_one_or_none()

    def create_user_with_profile(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str,
        role: str,
        diet: str,
        allergens: list[str],
        city: str,
        budget_paise: int | None,
        default_address: str | None = None,
    ) -> User:
        user = User(
            email=email.strip().lower(),
            password_hash=password_hash,
            full_name=full_name,
            role=role,
            is_active=True,
        )
        profile = UserProfile(
            user=user,
            diet=diet,
            allergens=list(allergens),
            city=city,
            budget_paise=budget_paise,
            default_address=default_address,
        )
        self.db.add(user)
        self.db.add(profile)
        self.db.flush()
        return user

    def get_profile_by_user_id(self, user_id: UUID) -> UserProfile | None:
        stmt = select(UserProfile).where(UserProfile.user_id == user_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def create_refresh_token(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> RefreshToken:
        record = RefreshToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        self.db.add(record)
        self.db.flush()
        return record

    def get_refresh_token_by_hash(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return self.db.execute(stmt).scalar_one_or_none()

    def revoke_all_user_refresh_tokens(self, user_id: UUID, now: datetime) -> int:
        res = self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)
