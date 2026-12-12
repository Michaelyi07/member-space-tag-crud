# 接口文档 — 标签增删改 API

> 基础地址按部署环境；鉴权走 S2-IAM 桩（header）。写接口（POST/PATCH/DELETE）
> 仅 `knowledge_admin`（知识管理员）与 `operations_supervisor`（运营主管），
> 其他角色 403。所有错误响应体统一为 `{"detail": {"code": "...", "message": "..."}}`。

## 鉴权头

| Header | 说明 |
|---|---|
| `X-User-Id` | 操作者 UUID（必填，格式错返回 401） |
| `X-User-Role` | 角色字面量（缺省 `user`，写接口非授权角色返回 403） |

## 1. 新建标签

```
POST /api/taxonomy/dicts/{dict}/tags
```

`{dict}` 为字典 code（如 `industry`，不存在返回 404 `dict_not_found`）。

请求体：

```json
{
  "code": "smart_mfg",
  "name": "智能制造",
  "definition": "制造环节的智能化改造类需求",
  "aliases": ["智能工厂"],
  "parent_id": null,
  "sort_order": 10
}
```

行为：`parent_id` 为空 → 一级标签（level=1，path=`/smart_mfg/`）；有父级 →
level=父级+1，path=父级 path 拼接本 code。层级超字典 `max_depth` → 422
`max_depth`；同字典内 code 冲突 → 409 `tag_code_exists`。
**默认状态 `draft`，复核后生效**（复核流见 S2-TAX-003）。

成功响应 `201`：

```json
{
  "id": "0f0e...",
  "dict_id": "d001...",
  "code": "smart_mfg",
  "name": "智能制造",
  "parent_id": null,
  "path": "/smart_mfg/",
  "level": 1,
  "aliases": ["智能工厂"],
  "definition": "制造环节的智能化改造类需求",
  "status": "draft",
  "sort_order": 10
}
```

## 2. 修改标签

```
PATCH /api/taxonomy/tags/{id}
```

可改字段（均可选，未传不生效）：`name`、`definition`、`aliases`、`sort_order`、
`parent_id`。**修改上级时**：本标签与全部子孙标签的 `path`/`level` 在同一事务内
重算（子树前缀重写）；环（挂到自己的子孙下）→ 422 `cycle`；自引用 → 422
`self_parent`；超深 → 422 `max_depth`；把仅改名称的请求不会触发重挂
（exclude_unset 语义）。

示例：把 `/root/a/`（level 2）挂到 `/b/` 下 →

```json
{"parent_id": "<b 的 id>"}
```

响应 `200`：`path="/b/a/"`，`level=2`，且 `/root/a/a1/` 等全部子孙同步变为
`/b/a/a1/`（level 3）。

## 3. 删除标签

```
DELETE /api/taxonomy/tags/{id}
```

仅允许删除**从未生效过的草稿标签**（status=draft；pending_review 等非草稿状态 → 409
`tag_not_draft`）；曾生效（当前 active，或 history 任一行触碰过 active 状态——证据级判定）
→ **409** `tag_ever_activated`；存在未删子标签 → 422
`has_children`（子标签会悬空）。删除为软删除（`deleted_at` 置位），code 随即可复用。
PATCH 语义补充：`name`/`definition`/`aliases`/`sort_order` 传 null 视为未传（不支持置空）；
`parent_id` 传 null 表示移到根；新建 code 仅允许字母/数字/下划线/连字符（不含 `/`，
保护物化路径语义）。

成功响应 `200`：`{"id": "...", "deleted": true}`

## 4. 审计行为

三次写操作各写一行 `taxonomy_tag_history`（append-only）：

| change_type | old_state | new_state |
|---|---|---|
| create | null | 全字段快照（status=draft） |
| update | 变更前快照 | 变更后快照 |
| delete | 变更前快照 | null |

错误码速查：401 invalid X-User-Id / 403 角色不符 / 404 dict_not_found,
tag_not_found / 409 tag_code_exists, tag_ever_activated, tag_not_draft / 422
parent_not_found, self_parent, cycle, max_depth, has_children, empty_update。
