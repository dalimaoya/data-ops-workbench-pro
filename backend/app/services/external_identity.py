"""外部身份 → 本地 UserAccount 映射(IDP 无关,LDAP / OIDC / 钉钉 / 企微 / 飞书 共用)。

把"外部身份映射到本地账号"的安全规则集中一处,所有 OA 连接器复用,避免每接一家各写一套、规则漂移:
- 只按 (external_idp, external_id) 唯一匹配既有账号;external_id / external_idp 为空 → 拒绝(不建/不配)。
- JIT 建号一律用 default_role,且 superadmin/admin 钳到 viewer —— 外部身份永不直接成为管理员。
- username 撞上一个【非本外部身份】的本地账号 → 拒绝(防顶替本地管理员)。
- 本地账号被停用(status!='enabled')→ 拒绝(尊重本地停用,外部不复活)。
- 角色/状态由本地治理,不被外部覆盖;仅同步 display_name。建号置随机不可用 bcrypt(无本地密码)。
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from app.models import UserAccount, Department, _now_bjt

_NON_ASSIGNABLE = {"superadmin", "admin"}


@dataclass
class ExternalIdentity:
    external_idp: str            # ldap / oidc / dingtalk / wecom / feishu
    external_id: str             # 外部稳定标识(LDAP DN/objectGUID、OIDC sub、钉钉 unionId 等)
    username: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    department_code: Optional[str] = None
    raw: dict = field(default_factory=dict)


def safe_role(default_role: str) -> str:
    """钳制:外部身份永不直接成为管理员域角色(大小写/空白不敏感,杜绝 'Admin'/' admin' 绕过)。"""
    dr = (default_role or "").strip()
    return "viewer" if dr.lower() in _NON_ASSIGNABLE else (dr or "viewer")


def map_external_identity_to_account(
    db: Session, identity: ExternalIdentity, *, default_role: str,
) -> Optional[UserAccount]:
    if not (identity.external_id or "").strip():
        return None
    if not (identity.external_idp or "").strip():
        return None

    existing = db.query(UserAccount).filter(
        UserAccount.external_idp == identity.external_idp,
        UserAccount.external_id == identity.external_id,
    ).first()
    if existing is not None:
        if existing.status != "enabled":
            return None
        if identity.display_name and existing.display_name != identity.display_name:
            existing.display_name = identity.display_name
            existing.updated_at = _now_bjt()
        return existing

    clash = db.query(UserAccount).filter(UserAccount.username == identity.username).first()
    if clash is not None:
        if clash.external_idp == identity.external_idp and clash.external_id == identity.external_id:
            return clash if clash.status == "enabled" else None
        return None  # 同名本地/他源账号 → 拒绝顶替

    account = UserAccount(
        username=identity.username,
        password_hash=_unusable_password_hash(),
        role=safe_role(default_role),
        display_name=identity.display_name or identity.username,
        status="enabled",
        department_id=_resolve_department_id(db, identity.department_code),
        external_idp=identity.external_idp,
        external_id=identity.external_id,
    )
    db.add(account)
    db.flush()
    return account


def _unusable_password_hash() -> str:
    from app.utils.auth import hash_password
    return hash_password(secrets.token_urlsafe(32))


def _resolve_department_id(db: Session, department_code: Optional[str]) -> Optional[int]:
    if not department_code:
        return None
    row = db.query(Department.id).filter(
        Department.dept_code == str(department_code),
        Department.status == "enabled",
    ).first()
    return int(row[0]) if row else None
