# 离线授权发证工具链 (P6 / Phase 0)

`license_tool.py` —— 在 **air-gapped 发证机** 上给客户铸造签名 license。

> Phase 0 目标:打通「发证 → 导入 → 验签 → 门禁生效」端到端,解掉此前
> `/api/license/import` 因**出厂无公钥而恒 400** 的死结。

## 一次性:生成厂商密钥对

```bash
backend/.venv/bin/python backend/scripts/license_tool.py keygen \
    --out-priv /secure/offline/license_private.pem \
    --out-pub  data/license_public.pem \
    --password '<强口令>'
```

- **私钥** `license_private.pem`:**永不出厂、永不入库、永不进 git**,只留在发证机/HSM。
- **公钥** `license_public.pem`:随产品出厂,放运行实例的 `DATA_DIR`(=项目根 `data/`,
  即 `verify.LICENSE_PUBLIC_KEY_PATH`)。`gate` 用它验签。
- ⚠️ `*.pem` 与 `data/` 默认被 `.gitignore`。打包发布时需把公钥 **bake 进镜像/安装包**
  (`docker cp` / 安装脚本写入 / `git add -f` 到一个非 `.pem` 命名的发布资产),否则装机后
  `import` 仍会 400。

## 发证流程(每个客户)

1. **客户取机器码**:客户在其部署上调 `GET /api/license/fingerprint`(或在该机跑
   `license_tool.py fingerprint`),把 `fingerprint`(原始 sha256)发回。
2. **发证方铸证**:填 `order.example.json`(订购单),然后:
   ```bash
   python backend/scripts/license_tool.py issue \
       --priv /secure/offline/license_private.pem --password '<强口令>' \
       --order order_客户.json \
       --machine-fingerprint <客户机器码> \
       --out SF1529-DOWB-2026-000137 --self-verify
   ```
   产出 `*.lic`(**权威导入件**)+ `*.xml`(Sefonsoft 风格外观件,政采交付/人工核对用)。
3. **回传 `.lic`**,客户 `POST /api/license/import` 上传 → gate 即刻生效。

自测可用 `--for-this-machine` 直接绑定当前机器,免去取码。

## 命令速查

| 命令 | 作用 |
|---|---|
| `keygen` | 生成 Ed25519 密钥对(私钥离线、公钥出厂) |
| `issue` | 按订购单铸造 `.lic`(+`.xml`),`--self-verify` 铸完自校验 |
| `verify <file.lic>` | 用公钥校验签名 + 校产品码 + 校本机绑定 + 解码授权内容 |
| `fingerprint` | 打印本机机器码(原始指纹 + Sefonsoft 分组码) |

## Phase 0 边界(已知、刻意)

- 签名覆盖引擎现有 **11 个字段**(`verify._SIGNED_FIELDS`):`license_no / product /
  machine_fingerprint / max_projects / max_users / modules / plugin_keys / feature_flags /
  issued_at / expires_at / grace_days`。本工具复用引擎自身的 `canonical_bytes` + `sign_canonical`
  作**单一真相源**,签名口径不会漂移。
- Sefonsoft 元数据(vendor / project / client / stage / servers / product / properties)
  当前**仅进 `.xml` 外观件**,不进签名 body。待 Phase 1 把规范化升级为「整 body 全签」+
  产品码成员判定后,这些字段才进入签名保护范围;`/import` 也将增加收 `.xml` 的解析路径。
- 机器绑定为**软绑定**(`sha256(install_uuid)`,可随 `platform_backup` 恢复;复制 `data/`
  即可克隆)。这是政企 air-gapped 备份可恢复的刻意取舍,非防盗版强绑定。
- `grace_days=0`(零宽限)**暂不可表达**:`import_license_doc` 以 `int(grace_days or 7)` 落库,
  把 0 强转成 7(既有引擎遗留,已记 task 待修)。工具能签出 0,但导入会变 7;需真正零宽限请等引擎修复。

## 测试

```bash
cd backend && .venv/bin/python -m pytest tests/test_p6_license_tooling.py -q
```
覆盖:签名往返/篡改/错钥、`build_body` 仅签名字段+产品码钉死、XML 外观嵌同一签名+转义、
**铸出证书落库后 gate 判 active**、过期/宽限/指纹不符各自终态。
