"""User-management permission boundary tests."""

import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models import UserAccount
from app.routers.users import _ensure_can_manage_target, validate_password_strength


def make_user(user_id: int, role: str) -> UserAccount:
    return UserAccount(
        id=user_id,
        username=f"{role}_{user_id}",
        password_hash="hash",
        role=role,
        status="enabled",
    )


def assert_denied(actor_role: str, target_role: str, expected_status: int) -> None:
    with pytest.raises(HTTPException) as exc:
        _ensure_can_manage_target(make_user(1, actor_role), make_user(2, target_role), "测试")
    assert exc.value.status_code == expected_status


def test_superadmin_can_manage_admin_operator_and_viewer() -> None:
    actor = make_user(1, "superadmin")

    for target_role in ("admin", "operator", "viewer"):
        _ensure_can_manage_target(actor, make_user(10, target_role), "测试")


def test_admin_can_only_manage_operator_and_viewer() -> None:
    actor = make_user(1, "admin")

    _ensure_can_manage_target(actor, make_user(2, "operator"), "测试")
    _ensure_can_manage_target(actor, make_user(3, "viewer"), "测试")
    assert_denied("admin", "admin", 403)
    assert_denied("admin", "superadmin", 403)


def test_user_management_endpoint_rejects_self_management() -> None:
    same_actor = make_user(1, "superadmin")

    with pytest.raises(HTTPException) as exc:
        _ensure_can_manage_target(same_actor, same_actor, "测试")

    assert exc.value.status_code == 400


def test_password_strength_requires_length_case_and_digit() -> None:
    for password in ("Short1", "lowercase1", "UPPERCASE1", "NoDigitPassword"):
        with pytest.raises(HTTPException):
            validate_password_strength(password)

    validate_password_strength("StrongPwd1")
