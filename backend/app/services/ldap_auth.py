"""LDAP / AD 认证(P3 OA 接入第一刀:纯内网身份源)。

设计:认证层(verify)与身份映射层(map→本地 UserAccount)解耦;本地仍签发自己的 {sub,role} JWT,
下游 require_role / 文件夹权限 / 审批 全不变。LDAP 关闭(无 ldap_config)时 authenticate_via_ldap 立即返回
None,登录流 100% 不变(默认零回归)。

可测试性:LDAP 协议交互抽象为 LdapConnector(search_user / verify_password),真实实现 _Ldap3Connector
**懒加载 ldap3**(关闭时不导入、未安装也不影响其它功能与门禁);测试注入假 connector,无需真实服务器或 ldap3。

安全:
- JIT 建号一律用 default_role,且 superadmin/admin 被钳到 viewer(外部身份永不直接成为管理员)。
- 只按 (external_idp='ldap', external_id) 匹配既有账号;若 username 撞上一个【非本 LDAP 身份】的本地账号 →
  拒绝(返回 None),防止顶替本地管理员。
- 本地账号被停用(status!='enabled')→ LDAP 登录也失败,尊重本地停用。
- 真实 AD 各家 schema/OU 差异大:server/bind/搜索基/过滤/属性映射全部可配,且端到端需现场维护窗口验证。
"""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from typing import Optional, Protocol

from sqlalchemy.orm import Session

from app.models import UserAccount, SystemSetting, Department, _now_bjt

LDAP_CONFIG_KEY = "ldap_config"
_NON_ASSIGNABLE_VIA_LDAP = {"superadmin", "admin"}


class LdapAuthError(Exception):
    """LDAP 服务器不可达 / 配置错误等"基础设施"故障(区别于"账号密码不对"=返回 None)。
    登录流捕获此异常后回落本地认证,避免外部服务器抖动锁死所有人。"""


@dataclass
class LdapConfig:
    enabled: bool = False
    server_uri: str = ""           # ldap://host:389 或 ldaps://host:636
    use_ssl: bool = False
    bind_dn: str = ""              # 服务账号 DN
    bind_password: str = ""
    user_search_base: str = ""
    user_filter: str = "(sAMAccountName={username})"  # 必含 {username};AD 常用 sAMAccountName,OpenLDAP 用 uid
    attr_username: str = "sAMAccountName"
    attr_display_name: str = "displayName"
    attr_email: str = "mail"
    attr_department: str = "department"
    id_attr: str = "distinguishedName"   # 外部稳定 id;取不到则回落用 DN
    default_role: str = "viewer"          # JIT 建号默认角色(最小权限)

    @staticmethod
    def from_dict(d: dict) -> "LdapConfig":
        known = {f for f in LdapConfig.__dataclass_fields__}  # noqa
        return LdapConfig(**{k: v for k, v in (d or {}).items() if k in known})

    @property
    def safe_default_role(self) -> str:
        return "viewer" if self.default_role in _NON_ASSIGNABLE_VIA_LDAP else (self.default_role or "viewer")


@dataclass
class LdapIdentity:
    external_id: str
    username: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    department_code: Optional[str] = None
    raw: dict = field(default_factory=dict)


class LdapConnector(Protocol):
    def search_user(self, username: str) -> Optional[dict]:
        """服务账号 bind + 按 user_filter 搜索 → {'dn': str, 'attrs': {name: value}},找不到返回 None。"""
        ...

    def verify_password(self, user_dn: str, password: str) -> bool:
        """以 user_dn + password 再 bind 一次,成功=密码正确。"""
        ...


def _escape_filter_value(value: str) -> str:
    """RFC 4515 LDAP 过滤器转义,防 LDAP 注入(如 username='*' 或 'a)(uid=*')篡改过滤器)。"""
    out = []
    for ch in value or "":
        if ch == "\\":
            out.append("\\5c")
        elif ch == "*":
            out.append("\\2a")
        elif ch == "(":
            out.append("\\28")
        elif ch == ")":
            out.append("\\29")
        elif ch == "\x00":
            out.append("\\00")
        else:
            out.append(ch)
    return "".join(out)


def build_user_filter(template: str, username: str) -> str:
    """把(转义后的)username 套进过滤器模板。用户输入永远先转义,绝不裸拼进 LDAP 过滤器。"""
    return (template or "").format(username=_escape_filter_value(username))


def _first(attrs: dict, key: str) -> Optional[str]:
    if not key:
        return None
    v = attrs.get(key)
    if isinstance(v, (list, tuple)):
        v = v[0] if v else None
    return None if v is None else str(v)


def ldap_authenticate(
    config: LdapConfig,
    username: str,
    password: str,
    *,
    connector: Optional[LdapConnector] = None,
) -> Optional[LdapIdentity]:
    """校验 LDAP 账号密码 → 成功返回映射后的 LdapIdentity,账号/密码不对返回 None。
    服务器/配置故障抛 LdapAuthError。connector 可注入(测试用);默认走真实 ldap3。"""
    if not (username and password):
        return None
    if not config or not config.enabled:
        return None
    if "{username}" not in (config.user_filter or ""):
        raise LdapAuthError("ldap user_filter 必须包含 {username} 占位符")

    conn = connector or _Ldap3Connector(config)
    found = conn.search_user(username)
    if not found:
        return None  # 用户不存在
    user_dn = found.get("dn")
    if not user_dn:
        return None
    if not conn.verify_password(user_dn, password):
        return None  # 密码错误

    attrs = found.get("attrs") or {}
    external_id = _first(attrs, config.id_attr) or user_dn
    return LdapIdentity(
        external_id=external_id,
        username=(_first(attrs, config.attr_username) or username),
        display_name=_first(attrs, config.attr_display_name),
        email=_first(attrs, config.attr_email),
        department_code=_first(attrs, config.attr_department),
        raw=attrs,
    )


def map_identity_to_account(db: Session, identity: LdapIdentity, *, default_role: str) -> Optional[UserAccount]:
    """把 LDAP 身份映射到本地 UserAccount:按 external_id 命中则更新;未命中则 JIT 建号(最小权限)。
    冲突(username 撞非本 LDAP 身份的本地账号)或账号被停用 → 返回 None(登录失败)。"""
    if not (identity.external_id or "").strip():
        return None  # 防御:外部 id 缺失不匹配/不建号,避免空 id 把多个外部用户塌缩为同一账号(也为未来 IDP 兜底)
    role = "viewer" if default_role in _NON_ASSIGNABLE_VIA_LDAP else (default_role or "viewer")

    existing = db.query(UserAccount).filter(
        UserAccount.external_idp == "ldap",
        UserAccount.external_id == identity.external_id,
    ).first()
    if existing is not None:
        if existing.status != "enabled":
            return None  # 本地停用优先,LDAP 不复活
        # 同步显示名(角色/状态由本地治理,不被 LDAP 覆盖)
        if identity.display_name and existing.display_name != identity.display_name:
            existing.display_name = identity.display_name
            existing.updated_at = _now_bjt()
        return existing

    # 未按外部 id 命中:若 username 已被占用 → 防顶替,拒绝
    clash = db.query(UserAccount).filter(UserAccount.username == identity.username).first()
    if clash is not None:
        if clash.external_idp == "ldap" and clash.external_id == identity.external_id:
            return clash if clash.status == "enabled" else None
        return None  # 同名本地/他源账号,拒绝 LDAP 顶替

    dept_id = _resolve_department_id(db, identity.department_code)
    account = UserAccount(
        username=identity.username,
        password_hash=_unusable_password_hash(),  # 外部账号无本地密码,置不可用 hash
        role=role,
        display_name=identity.display_name or identity.username,
        status="enabled",
        department_id=dept_id,
        external_idp="ldap",
        external_id=identity.external_id,
    )
    db.add(account)
    db.flush()
    return account


def _unusable_password_hash() -> str:
    from app.utils.auth import hash_password
    return hash_password(secrets.token_urlsafe(32))  # 随机不可知,等同禁用本地密码登录


def _resolve_department_id(db: Session, department_code: Optional[str]) -> Optional[int]:
    if not department_code:
        return None
    row = db.query(Department.id).filter(
        Department.dept_code == department_code,
        Department.status == "enabled",
    ).first()
    return int(row[0]) if row else None


def get_ldap_config(db: Session) -> Optional[LdapConfig]:
    """读 SystemSetting('ldap_config') JSON;不存在/未启用 → None(登录流据此跳过 LDAP)。"""
    row = db.query(SystemSetting.setting_value).filter(
        SystemSetting.setting_key == LDAP_CONFIG_KEY,
    ).first()
    if not row or not row[0]:
        return None
    try:
        cfg = LdapConfig.from_dict(json.loads(row[0]))
    except Exception:
        return None
    return cfg if cfg.enabled else None


def authenticate_via_ldap(
    db: Session, username: str, password: str, *, connector: Optional[LdapConnector] = None,
) -> Optional[UserAccount]:
    """登录流入口:LDAP 关闭→None(走本地);LDAP 开但账号/密码不对/冲突→None;成功→本地 UserAccount。
    服务器故障抛 LdapAuthError(调用方应捕获并回落本地)。connector 仅测试注入,生产留空走真实 ldap3。"""
    config = get_ldap_config(db)
    if config is None:
        return None
    identity = ldap_authenticate(config, username, password, connector=connector)
    if identity is None:
        return None
    return map_identity_to_account(db, identity, default_role=config.safe_default_role)


class _Ldap3Connector:
    """真实 ldap3 实现。懒加载 ldap3:仅当 LDAP 启用并真的发起认证时才 import,
    故未安装 ldap3 不影响其它功能与门禁(测试用假 connector,不走这里)。"""

    def __init__(self, config: LdapConfig):
        self._c = config

    def _server(self):
        try:
            from ldap3 import Server
        except ImportError as e:  # pragma: no cover - 真实环境需装 ldap3
            raise LdapAuthError("未安装 ldap3,无法进行 LDAP 认证(pip install ldap3)") from e
        return Server(self._c.server_uri, use_ssl=self._c.use_ssl, get_info=None)

    def search_user(self, username: str) -> Optional[dict]:  # pragma: no cover - 需真实服务器
        from ldap3 import Connection
        from ldap3.core.exceptions import LDAPException
        try:
            conn = Connection(self._server(), user=self._c.bind_dn, password=self._c.bind_password, auto_bind=True)
        except LDAPException as e:
            raise LdapAuthError(f"LDAP 服务账号绑定失败:{e}") from e
        try:
            attrs = [a for a in {self._c.attr_username, self._c.attr_display_name,
                                 self._c.attr_email, self._c.attr_department, self._c.id_attr} if a]
            conn.search(self._c.user_search_base, build_user_filter(self._c.user_filter, username), attributes=attrs)
            if not conn.entries:
                return None
            entry = conn.entries[0]
            return {"dn": entry.entry_dn, "attrs": entry.entry_attributes_as_dict}
        except LDAPException as e:
            raise LdapAuthError(f"LDAP 搜索失败:{e}") from e
        finally:
            try:
                conn.unbind()
            except Exception:
                pass

    def verify_password(self, user_dn: str, password: str) -> bool:  # pragma: no cover - 需真实服务器
        if not password:
            return False  # 纵深防御:空密码绝不尝试 bind(某些目录会做匿名/未认证 bind 误判成功)
        from ldap3 import Connection
        from ldap3.core.exceptions import LDAPException
        try:
            conn = Connection(self._server(), user=user_dn, password=password, auto_bind=True)
            conn.unbind()
            return True
        except LDAPException:
            return False  # 绑定失败=密码错误
