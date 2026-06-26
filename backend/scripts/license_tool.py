#!/usr/bin/env python3
"""离线授权发证工具链 (P6 / Phase 0).

子命令:
  keygen      生成 Ed25519 厂商密钥对(私钥离线保管,公钥随产品出厂)
  issue       按订购单铸造一张签名 license(.lic JSON,可选 .xml 外观件)
  verify      用公钥校验一张 license,并打印解码后的授权内容
  fingerprint 打印本机机器码(指纹 + Sefonsoft 风格分组码),供客户抄送发证方

设计原则:**复用产品自身的 canonical_bytes + sign_canonical 作单一真相源**,
保证本工具铸出的证书一定能被运行中的 gate 验过(签名口径不会漂移)。

⚠️ 本工具应在 air-gapped 的「发证机」上运行;license_private.pem 永不出厂、永不入库、永不进 git。

当前(Phase 0)签名覆盖引擎既有的 11 个字段(见 verify._SIGNED_FIELDS)。
Sefonsoft 元数据(vendor/project/client/stage/servers/product/properties)先作为
.xml 外观件用于政采交付与人工核对;待 Phase 1 把规范化升级为「整 body 全签」后,
这些字段才进入签名保护范围。.lic(JSON)始终是 /import 导入的权威件。
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import sys
from typing import Optional
from xml.sax.saxutils import escape, quoteattr

# 让 `app` 包可被导入(scripts/ 的上一级是 backend/)
_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND = os.path.dirname(_HERE)
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

# 单一真相源:签名口径、字段集、产品码、公钥默认路径都取自引擎本身
from app.domains.license.verify import (  # noqa: E402
    PRODUCT,
    LICENSE_PUBLIC_KEY_PATH,
    _SIGNED_FIELDS,
    sign_canonical,
    verify_license_signature,
)
from app.domains.license import fingerprint as fp  # noqa: E402
from app.models import _now_bjt  # noqa: E402


# ─────────────────────────── 工具函数 ───────────────────────────

def _now_iso() -> str:
    """北京时区当前时间(与 gate 的 _now_bjt 同口径),naive ISO。"""
    return _now_bjt().replace(microsecond=0, tzinfo=None).isoformat()


def _validate_dt(name: str, value, *, allow_empty: bool = True):
    """校验 issued_at / expires_at 可被引擎 _parse_dt(datetime.fromisoformat)解析。

    防「坏日期被静默吞成永久授权」:发证方以为卖了到期证,系统却不设到期。
    """
    if value in ("", None):
        if allow_empty:
            return None
        raise SystemExit(f"{name} 不能为空")
    try:
        datetime.datetime.fromisoformat(str(value))
    except ValueError:
        raise SystemExit(f"无法解析的 {name}={value!r};请用 YYYY-MM-DD 或 ISO 8601(到期日留空=永久)")
    return value


def _coerce(v: str):
    """把命令行/订购单里的字符串值转成 int/float/bool/None,转不动就保留字符串。"""
    s = v.strip()
    low = s.lower()
    if low in ("null", "none", ""):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    # 整数:排除前导零(如 '007' 是 tier 码不是数字)与 '+'/' ' 等花样
    try:
        iv = int(s)
        if str(iv) == s:
            return iv
    except ValueError:
        pass
    # 浮点:仅当字面真像小数/科学计数(含 '.' 或 'e')才转,否则像 '007' 这种保留为字符串;
    # 同时拒绝 nan/inf('1e999'->inf 也在此被挡,避免非 RFC 的 NaN/Infinity 且 NaN!=NaN)
    if ("." in s) or ("e" in low):
        try:
            import math
            fv = float(s)
            if math.isfinite(fv):
                return fv
        except ValueError:
            pass
    return s


def _parse_kv_list(raw: Optional[str]) -> dict:
    """'concurrent=200,ai_daily=500,export=true' -> {'concurrent':200,...}"""
    out: dict = {}
    if not raw:
        return out
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair:
            continue
        if "=" not in pair:
            raise SystemExit(f"feature-flags 项缺少 '=': {pair!r}")
        k, val = pair.split("=", 1)
        out[k.strip()] = _coerce(val)
    return out


def _parse_csv(raw: Optional[str]) -> list:
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


def server_code(raw_fingerprint: str) -> str:
    """把原始 sha256 指纹呈现成 Sefonsoft 风格分组码 A-XXXXX-XXXXX-...(仅供人工抄送)。

    注意:签名绑定的仍是原始 16 进制指纹,分组码只是给客户念/抄的可读形态。
    """
    raw = (raw_fingerprint or "").encode("utf-8")
    b32 = base64.b32encode(raw).decode("ascii").rstrip("=")
    body = b32[:25].upper()
    groups = [body[i:i + 5] for i in range(0, 25, 5)]
    return "A-" + "-".join(groups)


# ─────────────────────────── 核心:keygen / build / issue ───────────────────────────

def generate_keypair(password: Optional[str] = None) -> tuple[bytes, bytes]:
    """返回 (private_pem, public_pem)。private 为 PKCS8;给了 password 则加密。"""
    priv = Ed25519PrivateKey.generate()
    enc = (
        serialization.BestAvailableEncryption(password.encode("utf-8"))
        if password
        else serialization.NoEncryption()
    )
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        enc,
    )
    pub_pem = priv.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv_pem, pub_pem


SCHEMA_V2 = "datalink-license/2.0"


def build_body(spec: dict, v2: bool = False) -> dict:
    """从订购单 spec 构造 body。

    v1(默认):**恰好** _SIGNED_FIELDS 这些键(引擎 11 字段白名单签名)。
    v2:在 v1 平铺字段(gate 仍直接读)基础上叠加 schema + 嵌套 metadata/servers/products
        (Sefonsoft 信息模型)。引擎 v2 对整 body 全签,嵌套字段一并受保护。
    """
    if not spec.get("license_no"):
        raise SystemExit("缺少 license_no")
    issued = _validate_dt("issued_at", spec.get("issued_at"), allow_empty=True) or _now_iso()
    expires = _validate_dt("expires_at", spec.get("expires_at"), allow_empty=True)  # None/"" = 永久
    servers = [s for s in (spec.get("servers") or []) if s]
    machine_fp = spec.get("machine_fingerprint") or (servers[0] if servers else "")
    source = {
        "license_no": str(spec["license_no"]),
        "product": PRODUCT,  # 始终钉死本产品码
        "machine_fingerprint": machine_fp,
        "max_projects": spec.get("max_projects"),
        "max_users": spec.get("max_users"),
        "modules": list(spec.get("modules") or []),
        "plugin_keys": list(spec.get("plugin_keys") or []),
        "feature_flags": dict(spec.get("feature_flags") or {}),
        "issued_at": issued,
        "expires_at": expires,  # None = 永久
        "grace_days": int(spec.get("grace_days") if spec.get("grace_days") is not None else 15),
    }
    body = {k: source.get(k) for k in _SIGNED_FIELDS}
    if not v2:
        return body

    body["schema"] = SCHEMA_V2
    body["servers"] = servers or ([machine_fp] if machine_fp else [])
    body["metadata"] = {
        "vendor": spec.get("vendor"),
        "project": spec.get("project"),
        "client": spec.get("client"),
        "stage": spec.get("stage") or "FORMAL",
        "creation_time": issued,
        "expire_date": expires,
    }
    props = {}
    if source["max_projects"] is not None:
        props["max_projects"] = source["max_projects"]
    if source["max_users"] is not None:
        props["max_users"] = source["max_users"]
    props.update(source["feature_flags"])
    body["products"] = [{
        "code": spec.get("product_code") or "DOWB_PRO",
        "name": spec.get("product_name") or "数据运维与智能填报平台",
        "version": spec.get("version") or "V6.0",
        "cluster": spec.get("cluster") if spec.get("cluster") is not None else 1,
        "properties": props,
        "modules": list(source["modules"]),
        "plugin_keys": list(source["plugin_keys"]),
    }]
    return body


def issue(spec: dict, private_key, v2: bool = False) -> dict:
    """铸造一张 license 文档:{'body': {...}, 'signature': '...'}。"""
    body = build_body(spec, v2=v2)
    sig = sign_canonical(body, private_key)
    return {"body": body, "signature": sig}


def to_xml(doc: dict, meta: dict) -> str:
    """把 license 投影成 Sefonsoft 风格 XML 外观件(交付/人工核对用,非导入权威件)。"""
    body = doc["body"]
    sig = doc["signature"]

    def a(v) -> str:  # attribute
        return quoteattr("" if v is None else str(v))

    def e(v) -> str:  # element text
        return escape("" if v is None else str(v))

    props = []
    if body.get("max_projects") is not None:
        props.append(f'      <Property name="max_projects" value={a(body["max_projects"])}/>')
    if body.get("max_users") is not None:
        props.append(f'      <Property name="max_users" value={a(body["max_users"])}/>')
    for k, v in (body.get("feature_flags") or {}).items():
        props.append(f'      <Property name={a(k)} value={a(v)}/>')
    props_xml = "\n".join(props) or "      <!-- 无 -->"

    mods = "\n".join(f'      <Module code={a(m)}/>' for m in (body.get("modules") or [])) or "      <!-- 无 -->"
    keys = "\n".join(f'      <Key>{e(k)}</Key>' for k in (body.get("plugin_keys") or [])) or "      <!-- 无 -->"

    server_list = body.get("servers") or ([body.get("machine_fingerprint")] if body.get("machine_fingerprint") else [])
    server_list = [s for s in server_list if s]
    servers = "\n".join(f"    <Server>{e(server_code(s))}</Server>" for s in server_list) or "    <!-- 未绑定机器码 -->"

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<License xmlns="http://secx.datalink.local" version="2.0" schema="datalink-license/phase0">
  <Metadata>
    <Vendor>{e(meta.get("vendor"))}</Vendor>
    <Project>{e(meta.get("project"))}</Project>
    <Client>{e(meta.get("client"))}</Client>
    <Stage>{e(meta.get("stage") or "FORMAL")}</Stage>
    <CreationTime>{e(body.get("issued_at"))}</CreationTime>
    <ExpireDate>{e(body.get("expires_at") or "永久")}</ExpireDate>
    <LicenseNo>{e(body.get("license_no"))}</LicenseNo>
    <GraceDays>{e(body.get("grace_days"))}</GraceDays>
    <!-- 签名覆盖 .lic(JSON)的 canonical body;.xml 仅为人工核对外观件 -->
    <Signature>{e(sig)}</Signature>
  </Metadata>
  <Servers>
{servers}
  </Servers>
  <Product name={a(meta.get("product_name") or "数据运维与智能填报平台")} code={a(meta.get("product_code") or "DOWB_PRO")} version={a(meta.get("version") or "V6.0")} cluster={a(meta.get("cluster") or 1)}>
    <Properties>
{props_xml}
    </Properties>
    <Modules>
{mods}
    </Modules>
    <PluginKeys>
{keys}
    </PluginKeys>
  </Product>
</License>
"""


def decode_summary(body: dict) -> str:
    lines = [
        f"  license_no : {body.get('license_no')}",
        f"  product    : {body.get('product')}",
        f"  机器指纹    : {body.get('machine_fingerprint') or '(未绑定)'}",
        f"  签发        : {body.get('issued_at')}",
        f"  到期        : {body.get('expires_at') or '永久'}  (grace {body.get('grace_days')}d)",
        f"  max_projects: {body.get('max_projects')}",
        f"  max_users   : {body.get('max_users')}",
        f"  modules     : {body.get('modules')}",
        f"  plugin_keys : {body.get('plugin_keys')}",
        f"  feature_flags: {body.get('feature_flags')}",
    ]
    return "\n".join(lines)


# ─────────────────────────── 子命令实现 ───────────────────────────

def cmd_keygen(args) -> int:
    # 发证机工具:默认产出到 CWD,绝不默认写进运行实例的信任根 DATA_DIR
    # (否则首次 keygen 就给 live gate 装上信任根,任何用此私钥签的证立即激活)。
    out_priv = args.out_priv or os.path.join(os.getcwd(), "license_private.pem")
    out_pub = args.out_pub or os.path.join(os.getcwd(), "license_public.pem")
    for p in (out_priv, out_pub):
        if os.path.exists(p) and not args.force:
            raise SystemExit(f"已存在,加 --force 覆盖: {p}")
    priv_pem, pub_pem = generate_keypair(password=args.password)
    os.makedirs(os.path.dirname(os.path.abspath(out_priv)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_pub)), exist_ok=True)
    with open(out_priv, "wb") as f:
        f.write(priv_pem)
    os.chmod(out_priv, 0o600)
    with open(out_pub, "wb") as f:
        f.write(pub_pem)
    print("✅ 已生成 Ed25519 密钥对")
    print(f"   私钥(离线保管,勿入库/勿进 git): {out_priv}")
    print(f"   公钥(待出厂):                  {out_pub}")
    print(f"   ↳ 部署时把公钥拷到运行实例的信任根:{LICENSE_PUBLIC_KEY_PATH}")
    if not args.password:
        print("⚠️  私钥未加密。生产建议:license_tool.py keygen --password '<强口令>'")
    print("ℹ️  注:.pem 与 data/ 默认被 .gitignore;打包发布时需把公钥 bake 进镜像/安装包。")
    return 0


def cmd_issue(args) -> int:
    spec: dict = {}
    if args.order:
        if not os.path.exists(args.order):
            raise SystemExit(f"订购单文件不存在: {args.order}")
        with open(args.order, "r", encoding="utf-8") as f:
            spec.update(json.load(f))

    # 命令行覆盖订购单
    if args.license_no:
        spec["license_no"] = args.license_no
    if args.for_this_machine:
        spec["machine_fingerprint"] = fp.compute_fingerprint()
        spec["servers"] = [fp.compute_fingerprint()]
    elif args.machine_fingerprint:
        spec["machine_fingerprint"] = args.machine_fingerprint
    if args.servers is not None:
        spec["servers"] = _parse_csv(args.servers)
    if args.max_projects is not None:
        spec["max_projects"] = args.max_projects
    if args.max_users is not None:
        spec["max_users"] = args.max_users
    if args.modules is not None:
        spec["modules"] = _parse_csv(args.modules)
    if args.plugin_keys is not None:
        spec["plugin_keys"] = _parse_csv(args.plugin_keys)
    if args.feature_flags is not None:
        spec["feature_flags"] = _parse_kv_list(args.feature_flags)
    if args.expires is not None:
        spec["expires_at"] = args.expires or None
    if args.grace_days is not None:
        spec["grace_days"] = args.grace_days
    if args.issued_at:
        spec["issued_at"] = args.issued_at

    # 试用证:stage=TRIAL + 通配机器码(任意机器可激活)+ 默认 30 天,走 v2(stage 受签名保护)
    if args.trial:
        args.v2 = True
        spec.setdefault("stage", "TRIAL")
        if not spec.get("machine_fingerprint") and not args.for_this_machine:
            spec["machine_fingerprint"] = "*"
            spec["servers"] = ["*"]
        if not spec.get("expires_at"):
            days = args.trial_days if args.trial_days is not None else 30
            spec["expires_at"] = (_now_bjt().date() + datetime.timedelta(days=days)).isoformat()

    if not spec.get("machine_fingerprint"):
        print("⚠️  未提供机器码:此证书在任何机器上都将判为 invalid(无法激活)。"
              "请用 --machine-fingerprint <客户机器码> 或 --for-this-machine,或 --trial 签通配试用证。", file=sys.stderr)

    # 加载私钥
    pw = args.password.encode("utf-8") if args.password else None
    with open(args.priv, "rb") as f:
        private_key = load_pem_private_key(f.read(), password=pw)

    doc = issue(spec, private_key, v2=args.v2)

    out_prefix = args.out or spec.get("license_no") or "license"
    lic_path = out_prefix if out_prefix.endswith(".lic") else out_prefix + ".lic"
    with open(lic_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(f"✅ 已铸造 license(权威导入件): {lic_path}")
    print(decode_summary(doc["body"]))

    if not args.no_xml:
        meta = {
            "vendor": args.vendor or spec.get("vendor"),
            "project": args.project or spec.get("project"),
            "client": args.client or spec.get("client"),
            "stage": args.stage or spec.get("stage"),
            "product_code": args.product_code or spec.get("product_code"),
            "product_name": args.product_name or spec.get("product_name"),
            "version": args.version or spec.get("version"),
            "cluster": args.cluster if args.cluster is not None else spec.get("cluster"),
        }
        xml_path = (out_prefix[:-4] if out_prefix.endswith(".lic") else out_prefix) + ".xml"
        with open(xml_path, "w", encoding="utf-8") as f:
            f.write(to_xml(doc, meta))
        print(f"📄 已生成 Sefonsoft 风格外观件(交付/核对用,非导入件): {xml_path}")

    if args.self_verify:
        ok = verify_license_signature(doc["body"], doc["signature"],
                                      public_key_pem=private_key.public_key().public_bytes(
                                          serialization.Encoding.PEM,
                                          serialization.PublicFormat.SubjectPublicKeyInfo))
        print(f"🔎 自校验签名: {'通过 ✅' if ok else '失败 ❌'}")
        if not ok:
            return 1
    return 0


def cmd_verify(args) -> int:
    with open(args.file, "r", encoding="utf-8") as f:
        doc = json.load(f)
    body, sig = doc.get("body"), doc.get("signature")
    if not isinstance(body, dict) or not sig:
        raise SystemExit("文件不是有效的 license:缺 body 或 signature")

    pub_pem = None
    pub_path = args.pub or LICENSE_PUBLIC_KEY_PATH
    if os.path.exists(pub_path):
        with open(pub_path, "rb") as f:
            pub_pem = f.read()
    else:
        raise SystemExit(f"未找到公钥:{pub_path}(用 --pub 指定)")

    ok = verify_license_signature(body, sig, public_key_pem=pub_pem)
    print(f"签名校验   : {'通过 ✅' if ok else '失败 ❌'}  (公钥: {pub_path})")
    prod = body.get("product")
    prod_ok = prod == PRODUCT
    print(f"产品码匹配 : {'是 ✅' if prod_ok else f'否 ❌ (得到 {prod!r}, 期望 {PRODUCT!r})'}")
    bound = body.get("machine_fingerprint") or ""
    this_fp = fp.compute_fingerprint()
    match = bool(bound) and bound == this_fp
    print(f"本机绑定    : {'匹配 ✅' if match else '不匹配 ⚠️'}  (证书 {bound[:16]}… vs 本机 {this_fp[:16]}…)")
    print("解码内容:")
    print(decode_summary(body))
    if not ok:
        return 1
    return 0


def cmd_fingerprint(args) -> int:
    info = fp.describe_fingerprint()
    print("本机机器码(把以下信息交给发证方):")
    print(f"  指纹(签名绑定值): {info['fingerprint']}")
    print(f"  分组码(人工抄送): {server_code(info['fingerprint'])}")
    print(f"  算法            : {info['algorithm']}")
    print(f"  主机名          : {info['hostname']}")
    print(f"  install_uuid    : {info['install_uuid']}")
    return 0


# ─────────────────────────── argparse ───────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="license_tool.py",
        description="离线授权发证工具链 (P6 / Phase 0)。在 air-gapped 发证机上运行;私钥永不出厂。",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("keygen", help="生成 Ed25519 厂商密钥对")
    g.add_argument("--out-priv", help="私钥输出路径(默认 ./license_private.pem)")
    g.add_argument("--out-pub", help="公钥输出路径(默认 ./license_public.pem;部署时再拷进产品 DATA_DIR)")
    g.add_argument("--password", help="私钥加密口令(强烈建议生产使用)")
    g.add_argument("--force", action="store_true", help="覆盖已存在文件")
    g.set_defaults(func=cmd_keygen)

    i = sub.add_parser("issue", help="按订购单铸造一张签名 license")
    i.add_argument("--priv", required=True, help="厂商私钥 PEM 路径")
    i.add_argument("--password", help="私钥口令(若加密)")
    i.add_argument("--order", help="订购单 JSON(可被下列命令行参数覆盖)")
    i.add_argument("--out", help="输出前缀(默认 license_no);产出 <前缀>.lic 与 <前缀>.xml")
    i.add_argument("--license-no", help="授权编号")
    mfx = i.add_mutually_exclusive_group()
    mfx.add_argument("--machine-fingerprint", help="客户机器码(原始指纹,来自客户端 /api/license/fingerprint)")
    mfx.add_argument("--for-this-machine", action="store_true", help="绑定到当前机器(开发/自测用)")
    i.add_argument("--max-projects", type=int, help="项目数上限(省略=不限)")
    i.add_argument("--max-users", type=int, help="用户/席位上限(省略=不限)")
    i.add_argument("--modules", help="授权模块码,逗号分隔,如 mod.approval.pro,mod.ai.fill")
    i.add_argument("--plugin-keys", help="授权插件键,逗号分隔")
    i.add_argument("--feature-flags", help="特性位 k=v,逗号分隔,如 concurrent=200,ai_daily=500")
    i.add_argument("--expires", help="到期日 YYYY-MM-DD 或 ISO;空串=永久")
    i.add_argument("--grace-days", type=int, help="宽限天数(默认 15)")
    i.add_argument("--issued-at", help="签发时间 ISO(默认当前)")
    # Sefonsoft 外观件元数据(仅进 .xml)
    i.add_argument("--vendor"); i.add_argument("--project"); i.add_argument("--client")
    i.add_argument("--stage", choices=["TRIAL", "FORMAL"]); i.add_argument("--product-code")
    i.add_argument("--product-name"); i.add_argument("--version"); i.add_argument("--cluster", type=int)
    i.add_argument("--servers", help="多机机器码,逗号分隔(v2 多机/HA 集群授权;任一匹配即激活)")
    i.add_argument("--v2", action="store_true",
                   help="产出 v2 整 body 全签格式(含 Sefonsoft 嵌套 metadata/servers/products,堵嵌套篡改面)")
    i.add_argument("--trial", action="store_true",
                   help="签发试用证:stage=TRIAL + 通配机器码 '*'(可在任意机器激活,供内置试用证)+ 默认 30 天,自动走 v2")
    i.add_argument("--trial-days", type=int, help="试用天数(配合 --trial,默认 30)")
    i.add_argument("--no-xml", action="store_true", help="不产出 .xml 外观件")
    i.add_argument("--self-verify", action="store_true", help="铸完用对应公钥自校验一次")
    i.set_defaults(func=cmd_issue)

    v = sub.add_parser("verify", help="用公钥校验一张 license 并解码")
    v.add_argument("file", help="license 文件(.lic / .json)")
    v.add_argument("--pub", help=f"公钥 PEM(默认 {LICENSE_PUBLIC_KEY_PATH})")
    v.set_defaults(func=cmd_verify)

    f = sub.add_parser("fingerprint", help="打印本机机器码(供客户抄送发证方)")
    f.set_defaults(func=cmd_fingerprint)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
