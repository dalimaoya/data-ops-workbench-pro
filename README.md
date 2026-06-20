# 智能数据填报管理平台 (Smart Data Reporting Platform)

> 让政企非技术人员像用 Excel 一样，安全、规范、可追溯地完成数据填报与数据运维修订。

[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-green.svg)](https://www.gnu.org/licenses/agpl-3.0.html)

---

## 这是什么

面向政企项目交付现场与日常数据运营，解决两类场景：

1. **数据填报** — 业务用户以 Excel 风格在线录入 / 台账批量提交，替代「下发 Excel → 微信回收 → 人工粘贴」的旧流程；支持任务下发、进度追踪、审核、回写业务表。
2. **数据运维修订** — 运维在不接触数据库客户端的前提下，通过「平台模板 + 写前校验 + 差异预览 + 自动备份 + 全程留痕」安全修订业务结果表。

两个场景共享一个底座：**受控写入 + 写前自动备份 + 差异预览 + 版本回退 + 操作审计 + 能力开关。**

---

## 四大模块（console 前端）

| 模块 | 能力 |
|---|---|
| **项目空间** | 多项目隔离脊柱；项目总览（计数 / 趋势 / 动态）、项目新建与改名 |
| **数据管理** | 数据源接入（多 DB、连接测试、Schema 浏览）、库表纳管（目录树 / 归类 / 字段配置）、数据浏览与在线编辑（新增/删除/粘贴）、模板导入修订、批量导出导入（异步 zip）、版本回退 |
| **填报管理** | 表单设计（三落点：回写已纳管表 / 平台采集 / 新建表，单据 + 台账两种粒度）、填报工作台（多标签台账录入、整块粘贴自动扩行、数字主键自动分配）、填报记录、单据 + 批次的审核 / 回写 / 撤销 |
| **任务管理** | 表单 × 部门 × 周期下发、分部门完成度、催办、任务关闭 / 重开、一键去填报 |

---

## 核心能力

- **安全回写** — 写前自动整表备份、差异预览、回写后可整表回退 / 撤销单次回写
- **能力开关层（Capability）** — 53 项细粒度功能开关，超管可在「系统设置 → 能力开关」启停任意非核心能力（关闭后前端隐藏、后端返 403），与角色权限正交
- **系统级审计（AuditMiddleware）** — 核心写接口经单入口中间件自动落操作日志，含操作人 / 参数（敏感字段脱敏）/ 授权依据（authz_cap_key）留痕
- **多数据源** — MySQL / PostgreSQL / SQL Server / Oracle / 达梦(DM) / 人大金仓(KingbaseES) / SQLite
- **四级角色** — 超级管理员 / 管理员 / 操作员 / 只读，数据源级权限隔离
- **数字递增主键自动分配** — 填报 / 维护新增行时，单列整数主键由平台取 MAX+1 顺序补，无论该列是否真自增

---

## 技术栈

| 层级 | 技术 |
|---|---|
| 前端 | `console/` — React 19 + TypeScript + Ant Design 6 + Vite + Recharts |
| 后端 | Python 3.11 + FastAPI + SQLAlchemy 2.0 + Pydantic 2 |
| 认证 | JWT + bcrypt |
| 平台数据库 | SQLite（零配置，随数据目录走） |
| 打包 / CI | Nuitka（Windows / Linux）+ GitHub Actions（tag 触发发布 + push/PR 回归门禁） |

> 说明：仓库内 `frontend/` 为重构前的旧版前端（遗留保留）；`console/` 是当前主力前端。

---

## 快速启动（源码）

前置：Python 3.11+ / Node.js 20+

```bash
# 后端（端口 9590）
cd backend
python3.11 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
DATA_OPS_DATA_DIR=../data JWT_SECRET=change-me uvicorn app.main:app --port 9590

# 前端（开发模式，端口 5273，自动代理 /api 到后端）
cd console
npm install
npm run dev
```

| 项目 | 地址 |
|---|---|
| 控制台 | http://localhost:5273 |
| API 文档 | http://localhost:9590/docs |
| 默认账号 | `admin` / `dalimaoya`（超级管理员，首次登录请改密） |

---

## 仓库结构

```
.
├── backend/                 # FastAPI 后端
│   └── app/
│       ├── main.py          # 应用入口（中间件 / 路由 / 启动）
│       ├── models.py        # SQLAlchemy 模型
│       ├── routers/         # API 路由
│       ├── services/        # 业务服务（form_fill 填报 / data_export 等）
│       ├── capability/      # 能力开关层（registry / service / 装饰器 / 启动同步）
│       ├── audit/           # 系统级审计中间件
│       └── i18n/            # 后端多语言
├── console/                 # 当前主力前端（React 19 四模块）
├── frontend/                # 旧版前端（遗留）
├── docs/                    # 设计文档
├── .github/workflows/       # CI（ci.yml 回归门禁 / release.yml tag 发布 / build.yml）
└── README.md
```

---

## 安全 / 数据目录

- **平台库 / 备份 / 日志**：`data/`、`backups/`、`logs/` 均不入版本库；数据源密码加密存储，前端不回显。
- **审计**：所有核心写操作留痕（操作人 / 时间 / 参数脱敏 / 授权依据）。
- **写前备份**：每次回写前自动整表备份，支持整表回退。

---

## License

本项目采用 [AGPL-3.0](https://www.gnu.org/licenses/agpl-3.0.html)。允许学习、修改、分发（须以相同协议开源）；任何形式的部署（含网络服务）都须开源全部源代码；商业授权请联系作者。
