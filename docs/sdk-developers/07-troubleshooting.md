# 07 · 故障排查

> 先定位层次：**描述符 → 模块加载 → 资产合并 → UI 分配 → 研发策略 → Cooked 回读 → 游戏运行**。
> 每层都有自己的错误码；不要用一个“构建失败”概括所有问题。

## 1. 先看哪个文件

| 现象 | 先看 |
| --- | --- |
| CLI 直接退出/没有发现模块 | 终端 stderr；`discovery` |
| 构建失败 | `merge-error.json` → `code`/`details` |
| 某个 Mod 不生效 | `module-diagnostics.json` |
| 资产合并结果不对 | `merge-plan.json` 的 `mergedAssets`、`merged/*.json` |
| UI 分配失败 | `ui-plan.json` 的 `blockers`、`allocations`、`capacity` |
| Cooked 回读失败 | `ui-apply-report.json`（或 stderr 的 `UI_COOK_READBACK_MISMATCH`） |
| 研发策略阻断 | `blocked.json`、`research-policy.json` 的 `release`/`blockers` |
| 锁不可信 | `merge-lock.json` + `verify_lock` |

## 2. 模块加载

| 现象/错误码 | 原因 | 修复 |
| --- | --- | --- |
| `no Mod modules discovered (real or fixtures)` | `--mods` 目录不对，或没有 `mod.py` | 指向包含 `mod.py` 的目录；确认文件名就是 `mod.py` |
| 构建“成功”但用的是 fixture | `--use-fixtures auto` 在真实模块失败时回退 | 看 `discovery.selected` / `fallbackReason`；发布用 `--use-fixtures never` |
| `MODULE_MISSING_MOD_ID` | 模块没有 `MOD_ID` | 加 `MOD_ID = "..."` |
| `MODULE_INVALID_MOD_ID` | ID 含大写/空格/中文，或长度不足 3 | 用 `^[a-z0-9][a-z0-9._-]{2,127}$` |
| `MODULE_IMPORT_FAILED` | 模块导入时抛异常（语法/依赖/路径） | 单独 `python -c "import ..."` 或看 traceback；不要在模块顶层做重活 |
| `MODULE_REGISTER_FAILED` | `register()` 内校验失败 | 看异常消息；常见是重复 ID、非法状态、缺 `row/field` |
| `MODULE_DESCRIPTOR_ID_MISMATCH` | `descriptor()["id"] != MOD_ID` | 改成同一个字符串 |
| `MODULE_INVALID_DESCRIPTOR` | 描述符字段/物理字段/版本非法 | 对照 [02](02-mod-manifest-and-loading.md) §2 |
| `PARTIAL` 状态 | 合成描述符 / 没有 `register` / 没有操作 | 发布前补真实描述符与操作；用 `--strict-descriptors` |
| `MODULE_BLOCKED` | 存在不可合并操作 | 看 `operationBlockers`，逐项修 |

## 3. 资产操作与基线

| 错误码 | 原因 | 修复 |
| --- | --- | --- |
| `STALE_SOURCE_SHA` | `source_sha256` 不是原版提取 JSON 的 SHA | 用 `registry.source_sha("gun_data")`，或省略让中央填 |
| 仍然 `STALE_SOURCE_SHA` | 你填的是 Pak 成员/`.uasset`/产物 SHA | 改成 `research/PTRD/json/*.json` 的文件 SHA |
| `FULL_REPLACE_UNSUPPORTED` / `FULL_REPLACE_FORBIDDEN` | 用 `replace-asset` 改原版 | 拆成行/字段操作；新资产通道当前不开放 |
| `OPERATION_UNSUPPORTED` | 用了 `add_cooked_asset`、`add_grip_row`、`set_vector3`、`replace_row` | 换成可合并词汇；否则标记 `BLOCKED` |
| `INSERT_PAYLOAD_MISSING` | `insert-row` 没有完整 `Name`/`Value` | 改用 `clone-row` + `overrides` |
| `ENUM_PAYLOAD_MISSING` | `enum-insert` 缺 `member/value` | 补全；值必须 ≥ 当前哨兵 |
| `DUPLICATE_ROW_INSERT` | 两个 Mod 插入同一行 | 换行号或走互斥组裁决 |
| `DUPLICATE_ARRAY_ITEM` | `append-array` 加了已存在元素 | 去掉重复项 |
| `FIELD_CONFLICT` | 同一字段不同绝对 Set | 只保留一个，或用互斥组 |
| `FIELD_MERGE_CONFLICT` | 绝对 Set 与 Add/Multiply 混用，或 append 混用 | 统一语义，或拆字段 |
| `PRECONDITION_FAILED` | `rowAbsent`/`equals` 等不满足 | 检查原版当前值；不要假设它没变 |
| `PTRS_KIT_RESERVED` | 触碰 `attach_data` 行 108 | 行 108 永久保留；换行号 |
| `PTRS_KIT_ENABLED` | 模块把 `PTRS_KIT_ENABLED` 设为真 | r28 已实机崩溃；必须保持 `False` |

### 3.1 字段名找不到

`SOURCE_FIELD_MISSING`：资产里真实字段可能带后缀（`gun_damage_12_AB12CD…`）或可选标记（`shooting_mode_auto?`）。合并器先精确匹配，再按 `^字段名_\d+_` 唯一匹配；0 个或多个都会失败。先读 `research/PTRD/json` 里的实际 `Name`，不要凭记忆写。

## 4. UI 分配

| 错误码 | 原因 | 修复 |
| --- | --- | --- |
| `UI_ID_CONFLICT` | 硬编码了已被占用的 gun_type/行号/case | 把 `gun_type/data_row/select_row/attach_row` 留 `None`，交给分配器 |
| `ORIGINAL_UI_ID` | 使用了原版已占用的编号 | 同上 |
| `RESERVED_UI_ID_MISMATCH` | PTRD 保留编号被冒用 | 不要复用 13/10/11/10/0/12/108 |
| `UI_SWITCH_CAPACITY_EXHAUSTED` | 原版 switch 没有备用 case | 当前上限：2 个新武器；第三个需要重算 Kismet 偏移（未实现） |
| `LIVE_HUD_PATTERN_MISMATCH` | 活 HUD 字节码与已验证模式不符 | 不要改模式；先核对原版资产 |
| `ATTACHMENT_TARGET_GUN_NOT_IN_TABLE` | 新枪型不在 `attach_select` 数据里 | 先给目标枪型建选择行 |
| `ATTACHMENT_UI_CHAIN_MISSING` | 13+ 新枪没有原版配件 UI 分支 | 当前不支持；需要重写 switch |
| `ATTACHMENT_SLOT_ROW_MISSING` | 没有对应 `(gun, slot)` 选择行 | 新增行，或用已有槽位 |
| `UI_ENTRY_BLOCKED` | `UIExtension.status = "BLOCKED"` | 修完内容再改状态 |
| `UI_ALLOCATION_BLOCKED` | 以上任一 blocker | 看 `ui-plan.json.blockers`，逐项修 |

### 4.1 第二个新武器“能选但不能进活 HUD”

这是容量事实，不是 bug：活 HUD 只有 1 个备用 case（12），PTRD 已占。第二个新武器的 `liveHud` 会是 `BLOCKED`，选择器仍可用。不要为了“看起来通过”放宽门禁。

## 5. 研发策略

| 错误码 | 原因 | 修复 |
| --- | --- | --- |
| `LOCK_FINGERPRINT_MISMATCH` | 锁被手改或版本不对 | 重新生成锁，不要手编 |
| `LOCK_SOURCE_DRIFT` | staged 源表与锁的 `sourceFingerprints` 不一致 | 重新冻结源/锁，并记录变更 |
| `LOCK_BINDING_INCOHERENT` | ordinal/成员/选择行互相矛盾 | 以锁为准修注册表 |
| `REGISTRY_LOCK_DRIFT` | 模块注册的 ID 与锁绑定不一致 | 典型：`large_heavy_pistol` 模块写 `NewEnumerator14`，锁是 ordinal 11 / `NewEnumerator10` |
| `REGISTERED_ATTACHMENT_UNDECLARED` | 注册了配件但请求里没声明 | 在 `policy-request.json` 补声明 |
| `ATTACH_ROW_COLLISION` | 两个配件占同一行 | 显式行只用于已合并内容；其余让分配器分 |
| `ATTACH_ROW_NOT_IN_MERGED_TABLE` | 显式行在合并表里不存在 | 先合并行，或不要显式指定 |
| `ATTACH_COST_MISMATCH` | 声明费用与 `attach_need_point` 不同 | 以表为准；未定就留 `null` 并阻断 |
| `NOISE_DATA_ROW_REJECTED` | 把降噪写成 data row | 改成 `runtime_hook` 并标未证明 |
| `MOVEMENT_SPREAD_DATA_ROW_REJECTED` | 把运动散布写成全局 spread | 同上；需要姿态/移动散布 hook |
| `CHANNEL_UNKNOWN` / `VALUES_UNSPECIFIED` | 引用了未证明通道或没给数值 | 只使用证据表内通道；数值未定就阻断 |
| `PICKER_OVERFLOW_UNPROVEN` | 选择器 >4 项且无扩容证据 | 减项或实现并证明分页 |
| `UNEQUIP_CELL_MISSING` | 满 4 格且没有 `-1` 卸载格 | 不能声称可卸载；需要显式卸载动作 |
| `RESEARCH_ENTRY_NOT_REGISTERED` | 行号超过已注册按钮数组 | 先扩展 `UI_attach_box_main` 循环/数组并 Cooked 读回 |
| `WEAPON_RESEARCH_PRESENT` / `WEAPON_LICENSE_PRESENT` / `WEAPON_PICKER_RESEARCH_LABEL` | 武器仍有研发/许可/标签 | 删除；武器默认解锁 |
| `CAPABILITY_RUNTIME_CLAIM` | 声明“运行时已生效” | 改为 `runtimeProven=false` + 阻断 |
| `POLICY_FINGERPRINT_MISMATCH` | 策略正文被改 | 重新构建，不要手改 |

策略 CLI 退出码：`0` = READY，`3` = 可生成但发布阻断，`2` = `PolicyError`。

## 6. Cooked 回读

| 错误 | 原因 | 修复 |
| --- | --- | --- |
| `UI_COOK_TOOL_MISSING` | 找不到 `UAssetGUI.exe` | 用 `--uasset-gui` 指向实际路径 |
| `UI_COOK_FAILED` | UAssetGUI 没产出文件 | 看 UAssetGUI 自身输出；确认 JSON 是从原版派生的 |
| `UI_COOK_READBACK_MISMATCH` | imports/exports/字段/字节码回读不一致 | 不要手改 JSON；修适配器逻辑 |
| `UI_VANILLA_EXPORT_LOST` | 手术删除了原版 export | 保留原版所有对象名 |
| `UI_PLAN_BLOCKED` / `UI_PLAN_EMPTY` | 计划被阻断或没有可应用 patch | 先修 UI 分配；不要强行 `--allow-blocked` 发布 |

## 7. 锁

| 现象 | 原因 | 修复 |
| --- | --- | --- |
| `LOCK_FINGERPRINT_MISMATCH` | 手改了锁字段 | 重新运行构建；锁是输出，不是输入 |
| `LOCK_VERSION_UNSUPPORTED` | 锁版本与 SDK 不匹配 | 用对应 SDK 版本重新生成 |
| 两个环境指纹不同 | 输入/顺序/基线不同 | 锁只应由内容决定；检查是否混入时间戳/绝对路径/未排序集合 |

## 8. 运行期问题（不是本 SDK 能修的）

| 现象 | 说明 |
| --- | --- |
| 合并成功，但游戏里看不到武器 | 本 SDK 不部署、不构建 Pak；需要外部打包/安装流程 |
| 菜单里能选，但进入对局无枪线/无伤害 | R7 已知失败；需要运行期武器分发/开火修复与人工回归 |
| 弹药越打越多/百万级循环 | R7 已知失败（`check_ultra_ammo_by_weapon` 循环）；不要用静态测试掩盖 |
| B7/B8 没有悬停信息 | GUI 静态缺陷：新增 info button 仍只有 12 条 hover 绑定且 `Collapsed` |
| 第二个新武器没有活 HUD | 原版只有 1 个备用活 HUD case |
| 新枪型没有配件研发 UI | 原版配件分派只覆盖 0–12 |

## 9. 快速自检脚本

```python
from sdk.platform_sdk import load_descriptor_file, verify_lock_fingerprint
from sdk.weapon_extension_sdk import OriginalAssets, load_module, verify_lock
import json
from pathlib import Path

provider = OriginalAssets("research/PTRD/json")
load = load_module("mods/your_mod/mod.py", provider, allow_synthetic_descriptor=False)
print(load.status, load.error_code, load.operation_blockers)

lock = json.loads(Path("build/ReleaseProbe/R7/agent_d/merge/merge-lock.json").read_text(encoding="utf-8"))
print("lock ok:", verify_lock(lock))
```

## 10. 仍然卡住时

记录四样东西再提问/提交：

1. 执行的完整命令；
2. `merge-error.json` 或 `module-diagnostics.json`；
3. `merge-lock.json` 的 fingerprint；
4. 你的 `descriptor()` 与 `register()` 源码片段。

不要用删除原版资产、覆盖失败 Pak、跳过校验（如强行 `--allow-blocked-ui`）来“让错误消失”。