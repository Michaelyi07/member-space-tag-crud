# Dictionary & Tag Center: Tag CRUD APIs

标签增删改接口（Dictionary & Tag Center 家族工单，schema 与 S2-TAX-001 标签中心 /
S2-TAX-003 复核流兄弟单保持一致）。

## 运行与测试

```
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Windows
# Linux/macOS: python -m venv .venv && .venv/bin/pip install -r requirements.txt

# PostgreSQL 16 需在 127.0.0.1:5433（或用 DATABASE_URL 环境变量指定）：
#   createdb tag_crud_test
export DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/tag_crud_test
pytest tests/ -v
```

测试走真实 Alembic 迁移路径（downgrade base → upgrade head，不使用 create_all 绕过），
包含迁移可逆性用例。验证记录（真实命令与原始输出）见 `evidence/`。

## 接口（订单原文路径，逐字）

| 方法 | 路径 | 行为 |
|---|---|---|
| POST | `/api/taxonomy/dicts/{dict}/tags` | 新建标签，默认状态 `draft`，复核后生效；路径/层级按父级计算 |
| PATCH | `/api/taxonomy/tags/{id}` | 修改名称、定义、别名、排序与上级；**修改上级时本标签及全部子孙的 path 与 level 在单事务内重算**（子树前缀重写，FOR UPDATE 行锁） |
| DELETE | `/api/taxonomy/tags/{id}` | 仅允许删除**从未生效过**的草稿（status=draft）；曾生效（当前 active，或 history 任一行触碰过 active 状态——证据级判定，不依赖单一 change_type 词表）返回 409；非 draft 状态（如 pending_review）同样 409 `tag_not_draft` |

详细请求/响应示例见 `docs/api.md`；交互式文档 `/docs`（OpenAPI）。

## RBAC（S2-IAM 桩）

写接口仅允许两个角色（订单原文：只有知识管理员与运营主管有写权限）：
`knowledge_admin`（知识管理员）与 `operations_supervisor`（运营主管）；其余角色 403。
身份来自请求头 `X-User-Id` / `X-User-Role`（桩，见 iam.py）。

## 审计

每次修改（create/update/delete）都通过审计 SDK 桩（audit_sdk.py）写入
`taxonomy_tag_history`（append-only：tag_id / change_type / old_state / new_state）。
删除已生效标签的判定=证据级：history 任一行 old_state/new_state 触碰过
`status: active`（兄弟复核流写入的 proposal_create/new_state 即被覆盖）或
change_type=activate——即使标签后来转为 deprecated，激活证据仍在，仍拒绝删除（409）。

## S2-IAM / S2-AUDIT 对接点（依赖桩）

| 桩 | 集成点 | 现状 |
|---|---|---|
| S2-IAM（身份、角色与数据范围） | `src/tag_crud/iam.py`：header 身份 + 固定 org/site 数据范围 | 集成时只改本文件 |
| S2-AUDIT（审计 SDK） | `src/tag_crud/audit_sdk.py::record`：现直接写 history 表 | 集成时 SDK 接管 fan-out，调用点不变 |
| 复核流（S2-TAX-003） | 激活=写 status + history 行（其实测 change_type=`proposal_create`，new_state 含 status=active）；本单按证据级判定消费 | 测试中模拟该写入 |

## 统一约定落实

业务表统一含 id(UUID)、org_id、site_id、created_at、created_by、updated_at、
deleted_at（软删除）；金额字段本单不涉及；无硬编码密钥（连接串从 `DATABASE_URL`
环境变量读取）；不引入向境外发送数据的第三方 SDK；纯本地依赖（FastAPI/SQLAlchemy/
psycopg2），无境外数据回传。

## 测试结果

18 个用例全部通过（pytest on PostgreSQL 16.9 @ 127.0.0.1:5433，含 3 条验收用例、
边界（自引用/环/部分更新不触父级/子标签存在/pending_review 不可删/code 字符集/兄弟单激活证据）、RBAC 矩阵、history 断言、迁移可逆性）。
原始输出见 `evidence/pytest_output.txt`。
