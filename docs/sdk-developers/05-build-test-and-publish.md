# 05 · 构建、测试与发布

> 本页描述**构建期**流水线：发现 Mod → 解析 → 合并 → UI 计划 → 可选 Cooked 回读 → 报告/锁。
> 不包含 Pak 打包、部署或启动游戏。这些步骤即使要做，也在本 SDK 之外，并且需要人工验收。

## 1. 中央 CLI（唯一入口）

实现：[`scripts/r7_sdk_merge.py`](../../scripts/r7_sdk_merge.py)

```text
python scripts/r7_sdk_merge.py [参数]
```

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `--mods` | `mods` | 真实 Mod 根目录；递归查找 `mod.py` |
| `--fixtures` | `tests/r7_weapon_framework/fixtures` | 测试夹具目录 |
| `--use-fixtures` | `auto` | `auto` / `always` / `never` |
| `--hybrid` | 关 | 真实模块中可加载的用真实，其余 ID 用 fixture 补齐 |
| `--original` | `research/PTRD/json` | 原版提取 JSON 基线（只读） |
| `--out` | `build/ReleaseProbe/R7/agent_d/merge` | 计划/锁/合并输出；**必须**位于 `build/ReleaseProbe/R7/agent_d/` 下 |
| `--ui-out` | `build/ReleaseProbe/R7/agent_d/ui` | UI JSON/Cooked/回读输出 |
| `--apply-ui` | 关 | 对 UI 计划执行 JSON 手术（可选 Cook） |
| `--cook` | 关 | 用 UAssetGUI `fromjson → tojson` 生成并回读 `.uasset/.uexp` |
| `--uasset-gui` | `tools/UAssetGUI-v1.1.0/UAssetGUI.exe` | Cook 工具路径 |
| `--allow-blocked-ui` | 关 | 允许带 UI blocker 继续（输出会标记 blocked） |
| `--allow-partial-modules` | 关 | 排除 BLOCKED 模块继续，报告为 partial |
| `--strict-descriptors` | 关 | 拒绝合成描述符（必须提供真实描述符） |
| `--dry-run` | 关 | 不写任何文件 |

### 1.1 `--use-fixtures auto` 的陷阱

默认 `auto` 的规则是：

- 真实模块存在 → 用真实；
- 真实模块构建失败且 fixture 存在 → **回退到 fixtures**，把失败原因写进 `discovery.fallbackReason`。

所以看到“构建成功”时，必须同时检查：

```json
{
  "discovery": {
    "selected": "real" | "fixtures" | "hybrid",
    "fallbackReason": { "code": "...", "message": "..." }
  }
}
```

发布前请用 `--use-fixtures never` 确认你的真实模块本身能过。

### 1.2 输出根限制

`run()` 会拒绝把 `--out` 写到 `build/ReleaseProbe/R7/agent_d/` 之外：

```text
refusing to write outside D:\G2Depart_ModVersion\build\ReleaseProbe\R7\agent_d: ...
```

这是保护，不是 bug。`--ui-out` 默认在同一棵树内，不要指到游戏目录或正式 Pak 目录。

## 2. 流水线做了什么

1. 发现 `mod.py`（真实/fixture/hybrid）；
2. `load_module` 逐个加载：描述符、注册表、资产操作、UI 条目、blocker；
3. `build_extension_plan`：
   - `platform_sdk.resolve_profile` 解析依赖/互斥/顺序/注册/补丁；
   - `probe_ui` 读取原版字节码/控件真实形态；
   - `plan_ui` 分配 gun_type/行号/case/控件行/活 HUD；
   - `merge_asset_operations` 为每个原版资产生成**唯一一份**合并结果；
   - 生成锁与状态；
4. 可选 `apply_ui_plan`：只从原版 JSON 出发，复用空闲 case、克隆控件、改单活 HUD 分支；`--cook` 时调用 UAssetGUI 并逐项回读；
5. 写出报告与锁。

## 3. 产物

| 文件 | 说明 |
| --- | --- |
| `merge-plan.json` | 报告正文（modules/mergedAssets/uiPlan/lock/blockers/statuses） |
| `merge-lock.json` | 可持久化锁（含 `fingerprint`） |
| `ui-plan.json` | UI 分配计划与 fingerprint |
| `merged/<asset>.json` | 每个资产唯一一份合并结果 |
| `module-diagnostics.json` | 每个 `mod.py` 的 status/error/blocker |
| `r7-merge-report.json` / `.md` | 人读/机读摘要（含 `deployment: "none"`、`pakBuilt: false`、`gameLaunched: false`） |
| `ui-apply-report.json` | UI 手术/Cooked 回读结果 |
| `ui/json/`、`ui/cooked/`、`ui/readback/` | UI JSON、Cooked 文件、回读 JSON |
| `merge-error.json` | 构建失败时的结构化错误 |

失败时也会写诊断（除非 `--dry-run`）。先看 `merge-error.json` 的 `code`/`details`，再看 `module-diagnostics.json`。

## 4. 状态与退出码

### 4.1 状态

| 状态 | 何时为真 |
| --- | --- |
| `OFFLINE_PLAN` | 计划/合并/校验通过（无 blocker 为 `pass`，有 blocker 为 `partial`） |
| `COOKED_STATIC_PASS` | 只有 `--apply-ui --cook` 且 UAssetGUI 回读一致时为 `COOKED_STATIC_PASS`；否则 `not-run` |
| `PUBLISHED_GAME_PASS` | 本 CLI **永远**输出 `not-run`；只能由人工游戏验收给出 |

`--apply-ui` 不带 `--cook` 时，UI 报告状态仍是 `OFFLINE_PLAN`，不是 `COOKED_STATIC_PASS`。

### 4.2 退出码

| 码 | 含义 |
| --- | --- |
| `0` | 成功 |
| `1` | 输出越界、没有发现模块、一般构建/UI 错误 |
| `2` | `UI_ALLOCATION_BLOCKED`、`MODULE_BLOCKED`，或最终 UI 计划仍为 BLOCKED |

## 5. 失败关闭（fail-closed）清单

| code | 含义 |
| --- | --- |
| `STALE_SOURCE_SHA` | 操作的 `source_sha256` 不等于原版 JSON 基线 |
| `FULL_REPLACE_UNSUPPORTED` / `FULL_REPLACE_FORBIDDEN` | 试图整资产替换 |
| `INSERT_PAYLOAD_MISSING` | `insert-row` 没给完整行对象 |
| `ENUM_PAYLOAD_MISSING` | `enum-insert` 缺 `member/value` |
| `PTRS_KIT_RESERVED` | 触碰 `attach_data` 行 108（已禁用的 PTRS kit） |
| `PTRS_KIT_ENABLED` | 模块把 `PTRS_KIT_ENABLED` 设为真 |
| `OPERATION_UNSUPPORTED` | `add-cooked-asset`、`add-grip-row`、`set-vector3`、`replace-row` |
| `MODULE_BLOCKED` | 模块存在不可合并操作 |
| `MODULE_INVALID` | 模块非法 |
| `MODULE_PARTIAL` | 仅在 API 调用方设置 `require_partial=True` 时出现；CLI 当前不暴露该开关 |
| `UI_ALLOCATION_BLOCKED` | UI 容量/ID/目标枪型/槽位/控件链任一失败 |
| `UI_SWITCH_CAPACITY_EXHAUSTED` | 原版 switch 没有备用 case；不重算 Kismet 偏移 |
| `LIVE_HUD_PATTERN_MISMATCH` | 活 HUD 字节码模式与已验证模式不符 |
| `ATTACHMENT_TARGET_GUN_NOT_IN_TABLE` / `ATTACHMENT_UI_CHAIN_MISSING` | 新枪型没有原版配件 UI 分支 |
| `LOCK_FINGERPRINT_MISMATCH` | 锁被手改或跨版本不一致 |
| `NO_MODULES` / `PROFILE_EMPTY` | 没有可构建输入 |

原则：**宁可不产出，也不产出半套 UI/半套资产。**

## 6. 静态测试 ≠ 游戏验收

| 静态（本 SDK 能证明） | 人工（本 SDK 不能证明） |
| --- | --- |
| JSON 结构、SHA 基线、字段匹配 | 菜单里真的能看到武器 |
| 行插入/字段合并结果 | 悬停信息、属性条、图标正确 |
| 锁指纹、计划确定性 | 能装备、能开火、能换弹、伤害正确 |
| UAssetGUI Cooked 回读（imports/export/字节码） | HUD/弹药显示、存档恢复、切枪不刷弹 |
| 策略/UI schema 的 fail-closed 检查 | 帧时间、streaming、崩溃 |

R7 的现场教训：静态合并通过，但更大重型手枪在真实游戏中出现过**无枪线/无伤害**与百万级弹药循环；这就是为什么 `PUBLISHED_GAME_PASS` 不能由静态工具代签。

## 7. 测试入口

在仓库根执行（按需选择）：

```text
python -m pytest tests/platform -q
python -m pytest tests/r7_weapon_framework -q
python -m pytest tests/r7_ptrd -q
python -m pytest tests/r7_large_heavy_pistol -q
python -m pytest tests/r7_huge_smg_drum -q
python -m pytest tests/r71_research -q
python -m pytest tests/r72_research_policy -q
python -m pytest tests/r72_research_ui -q
python -m pytest tests/sdk_developer_docs -q
```

这些测试的定位：

- `tests/platform`：描述符/SemVer/依赖/互斥/锁；
- `tests/r7_weapon_framework`：模块契约、合并、UI 适配、负面用例；
- `tests/r7_ptrd`、`tests/r7_large_heavy_pistol`、`tests/r7_huge_smg_drum`：三个真实 Mod 的声明/基线；
- `tests/r71_research`、`tests/r72_research_policy`、`tests/r72_research_ui`：研发策略与 UI schema；
- `tests/sdk_developer_docs`：本目录的文档链接、代码块可编译、最小 API、示例注册、clone-row 证明。

测试是否实际执行、结果如何，记录在 [STATUS.md](STATUS.md)；不要在没有运行的情况下写“全部通过”。

## 8. 发布前检查清单

- [ ] `descriptor()` 的 `id` 与 `MOD_ID` 一致，`target` 是实际验证过的 `g2depart` / `4.27` / `V11`。
- [ ] `artifact.sha256` 是最终分发产物的真实 SHA，不是占位符，也不是描述符自身的 SHA。
- [ ] `--use-fixtures never --strict-descriptors` 能过；没有 `fallbackReason`。
- [ ] `source_sha256` 是原版 JSON 基线；不是 Pak 成员 SHA。
- [ ] 没有 `replace-asset` 原版资产、没有 `add-cooked-asset`、没有触碰行 108。
- [ ] UI 编号来自分配器/锁，不是硬编码；`UI_ID_CONFLICT`/`ORIGINAL_UI_ID` 为零。
- [ ] 锁指纹可校验：`verify_lock(plan.lock)` 或 `verify_lock_fingerprint(plan.lock)`。
- [ ] 静态测试全绿；`COOKED_STATIC_PASS` 只在真正 `--cook` 回读一致时声明。
- [ ] 人工游戏验收完成前，状态保持 `OFFLINE_PLAN`/`COOKED_STATIC_PASS`，绝不写 `PUBLISHED_GAME_PASS`。
- [ ] 许可证与署名：模型/贴图/字体逐项确认；Ravenfield 资产不得再分发。
- [ ] 失败 Pak、失败锁、历史日志保留；不覆盖。

## 9. 回滚与保留

- 构建产物只在 `build/ReleaseProbe/R7/agent_d/`（或你显式指定的、仍在该根下的目录）。
- 回滚 = 丢弃本次构建目录；**不要**删除/覆盖 `dist/PTRD41/G2_PTRD41_r29_P.pak`、失败 R7 Pak、正式游戏 Pak、存档。
- 锁与报告是证据：保留 `merge-lock.json`、`merge-plan.json`、`module-diagnostics.json`、`ui-apply-report.json`。
- 如果用了 `--cook`，`ui/cooked/` 只是候选资产，不是部署；部署是另一个需要人工确认的步骤。

## 10. 许可证

- `mods/ptrd_sdk/mod.py` 声明模型作者 `a.lex.dd200309`、`CC BY 4.0`，署名记录在 `assets/source/PTRD41/attribution.json`。
- `mods/huge_smg_drum/mod.py` 的声明许可证是 `MIT`；其模型是原版 donor BP 的重命名/缩放副本，发布前仍需确认原版资产条款。
- 更大重型手枪是原版资产的派生数据，`license` 字段为 `internal-test`，不应作为公开分发许可。
- **Ravenfield 第三方模型/贴图没有明确再分发许可**，只能本地沙箱参考，不得进入公开发布 Pak。
- `license` 缺省表示“未知”，不是“公共领域”。