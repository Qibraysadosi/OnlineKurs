"""Create an administrator (or promote an existing user): `python -m app.db.create_admin`.

Production-safe: no demo data and no publicly known passwords. The password is read from the
ADMIN_PASSWORD environment variable or asked interactively. When the site has no categories
yet, the standard ones are added so teachers can publish right away (`--no-categories` skips).
"""

import argparse
import getpass
import os
import sys

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password, validate_password_bytes
from app.db.base import Base
from app.db.seed import CATEGORIES
from app.db.session import SessionLocal, engine
from app.models import Category, User, UserRole
from app.services.slugs import generate_category_slug

MIN_PASSWORD_LENGTH = 8


def check_password(password: str) -> str | None:
    """Uzbek error message, or None when the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Parol kamida {MIN_PASSWORD_LENGTH} belgidan iborat bo'lishi kerak"
    try:
        validate_password_bytes(password)
    except ValueError as exc:
        return str(exc)
    return None


def create_admin(
    db: Session, email: str, full_name: str, password: str, *, with_categories: bool = True
) -> tuple[User, bool, int]:
    """Return (admin, created, categories_added). An existing account is promoted to admin and
    gets the new password."""
    email = email.strip().lower()
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    created = user is None
    if user is None:
        user = User(email=email, full_name=full_name.strip() or "Administrator", role=UserRole.admin,
                    password_hash=hash_password(password))
        db.add(user)
    else:
        user.role = UserRole.admin
        user.is_active = True
        user.password_hash = hash_password(password)
    added = 0
    if with_categories and not db.execute(select(func.count(Category.id))).scalar_one():
        for name, icon, description in CATEGORIES:
            db.add(Category(name=name, slug=generate_category_slug(db, name), icon=icon,
                            description=description))
            db.flush()
            added += 1
    db.commit()
    db.refresh(user)
    return user, created, added


def _ask_password() -> str:
    env_password = os.environ.get("ADMIN_PASSWORD")
    if env_password:
        return env_password
    first = getpass.getpass("Parol: ")
    second = getpass.getpass("Parolni takrorlang: ")
    if first != second:
        raise SystemExit("XATO: parollar bir xil emas")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Administrator yaratish yoki mavjud foydalanuvchini admin qilish."
    )
    parser.add_argument("--email", help="admin email manzili")
    parser.add_argument("--name", default="Administrator", help="to'liq ism")
    parser.add_argument(
        "--no-categories", action="store_true", help="standart kategoriyalarni qo'shmaslik"
    )
    args = parser.parse_args(argv)

    raw_email = args.email or input("Email: ")
    try:
        email = validate_email(raw_email.strip(), check_deliverability=False).normalized
    except EmailNotValidError as exc:
        print(f"XATO: email noto'g'ri: {exc}", file=sys.stderr)
        return 1
    password = _ask_password()
    problem = check_password(password)
    if problem:
        print(f"XATO: {problem}", file=sys.stderr)
        return 1

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        user, created, added = create_admin(
            db, email, args.name, password, with_categories=not args.no_categories
        )
    action = "yaratildi" if created else "admin qilindi, paroli yangilandi"
    print(f"Administrator {user.email} {action}.")
    if added:
        print(f"{added} ta standart kategoriya qo'shildi.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
