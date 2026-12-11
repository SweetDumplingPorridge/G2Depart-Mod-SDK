# 08 · 迁移与版本稳定性

> 本页说明哪些东西可以依赖、哪些只是“当前实现”、以及旧 Mod 怎么迁移。
> 核心原则：**稳定 ID 与内容哈希是契约；行号、枚举 ordinal、控件下标是分配结果，不是契约。**

## 1. 版本面一览

| 面 | 当前值 | 稳定性 |
| --- | --- | --- |
| 离线描述符 | `descriptorVersion: 1` | 字段集固定；未知字段拒绝；升级必须升版本 |
| 平台锁 | `lockVersion: 1`，`sha256-canonical-json-v1` | 算法冻结；字段变更需升版本 |
| 武器扩展 SDK | `SDK_VERSION = "weapon-extension-sdk-v1"` | 模块契约（`MOD_ID`/`register`/`descriptor`）稳定 |
| 武器扩展锁 | `LOCK_VERSION = 1` | 同上 |
| UI 计划 | `UI_PLAN_VERSION = 1` | 计划结构稳定；分配结果不承诺跨 Profile 不变 |
| 研发政策 | `g2.r72.research-policy.v1` / `policyVersion = 1` | 字段可增，必须有迁移说明 |
| 研发 UI Schema | `g2.r72.research_ui.v1` | 模型/校验稳定；容量事实来自原版资产 |
| GUI 展示契约 | `g2.weapon.gui.v2`（proposed） | **未定稿**；不要在生产 Mod 中依赖 |
| 物理分发 | `.g2mod`/Pak 规范（独立文档） | 不属于本 SDK |

## 2. 哪些是稳定契约

可以依赖：

- Mod ID 正则与“发布后不可变”；
- `descriptorVersion: 1` 的字段名与类型；
- SemVer 2.0.0 与受限范围语法；
- `artifact.sha256` 作为产物身份；
- `descriptor_sha256()` 的规范化算法；
- 锁指纹算法与 `verify_lock_fingerprint` / `verify_lock`；
- 错误对象的 `code` 字段（机器可读）；
- 模块入口名：`MOD_ID`、`register(registry)`、`descriptor()`；
- `AssetOperation` 的 op 词汇与合并语义。

不要依赖：

- 某个 Mod 的最终 gun_type / data_row / select_row / case / 控件行；
- `RESERVED` 之外的“空闲编号”；
- `NewEnumeratorN` 末尾的 N 就是 ordinal；
- 合并输出的内部文件布局（`merged/*.json` 是实现细节）；
- 错误 `message` 的精确文案（用 `code`）；
- GUI v2 的字段名（未定稿）；
- 任何“运行期已加载”的假设。

## 3. 动态枚举与 UI 注册的稳定性

### 3.1 枚举

- `enum-insert` 会在当前哨兵前插入成员并抬升哨兵；这是**构建期**对 JSON 的修改。
- 插入后的数值是分配结果。当前锁里 PTRD 是 13、更大重型手枪是 11、哨兵 14；下一版可能变化。
- 内容 Mod 若硬编码 `NewEnumerator14`，一旦锁变化就会 `REGISTRY_LOCK_DRIFT` / `UI_ID_CONFLICT`。

### 3.2 UI

- `UIExtension` 的 `gun_type/data_row/select_row/attach_row` 留 `None` 是最稳的写法。
- 分配器的容量来自原版字节码探测（`probe_ui`），不是配置文件；原版资产变了，容量就可能变。
- `ui-plan.json` 的 fingerprint 是该轮分配的证据；不要跨轮复用旧编号。

### 3.3 锁绑定的含义

`build/ReleaseProbe/R7/main/weapon-ids.lock.json` 记录：

```text
g2.large_heavy_pistol: ordinal 11, member NewEnumerator10, gunDataRow 11, selectRow 12
g2.ptrd41:             ordinal 13, member NewEnumerator13, gunDataRow 10, selectRow 11
enumSentinel: 14
```

这是**当前 Profile 的冻结事实**，不是永久 API。跨游戏版本/内容集合时必须重新生成锁，并按新锁迁移。

## 4. 迁移配方

### 4.1 从“Pak 成员 SHA”迁移到“原版 JSON 基线 SHA”

旧写法（会 `STALE_SOURCE_SHA`）：

```python
source_sha256 = "882557cb...e2a7bc"   # r29 Pak 产物 SHA
```

新写法：

```python
source_sha256 = registry.source_sha("gun_data")   # 原版提取 JSON
```

或省略，让中央基线补齐（会记警告）。

### 4.2 从硬编码 ordinal 迁移到锁/分配器

旧写法：

```python
UIExtension(..., gun_type=14, data_row=11, select_row=12)
```

新写法：

```python
UIExtension(..., gun_type=None, data_row=None, select_row=None)
```

如果必须引用某个已冻结绑定（例如 PTRD），从锁读取，不要抄常量：

```python
import json
from pathlib import Path

lock = json.loads(Path("build/ReleaseProbe/R7/main/weapon-ids.lock.json").read_text(encoding="utf-8"))
binding = lock["bindings"]["g2.ptrd41"]
assert binding["ordinal"] == 13
```

### 4.3 从 `Change`（v0.1）迁移到 `AssetOperation`（v0.2）

`Change` 仍然可用，但它只表达“对已注册武器的属性补丁”，不会写入 cooked 资产。新 Mod 应使用：

```python
registry.register_asset_operation(AssetOperation(
    mod=MOD_ID,
    asset="gun_data",
    op="set-field",
    row="10",
    field="gun_damage",
    value=4500.0,
    source_sha256=registry.source_sha("gun_data"),
))
```

### 4.4 从合成描述符迁移到真实描述符

合成描述符只用于离线计划：

```text
version = 0.0.0, build = synthetic, artifact.sha256 = sha256(mod.py)
```

发布前必须提供真实 `descriptor()`，并用 `--strict-descriptors` 验证。

### 4.5 从 fixture 回退迁移到真实模块

- `--use-fixtures auto` 成功不代表你的模块成功；
- 用 `--use-fixtures never --strict-descriptors`；
- 看 `discovery.fallbackReason` 是否消失；
- 看 `module-diagnostics.json` 是否还有 `BLOCKED`。

### 4.6 GUI v1 → v2（未来）

- v1 只声明 `UIExtension` 的几个字段；
- v2（proposed）会通过 `Weapon.properties` + `UIExtension.detail` 传入展示声明，由独立适配器兼容旧 Mod；
- **不要在内容 Mod 里自己计算信息条数值**；v2 的字段与适配器尚未定稿。

## 5. 描述符升级规则

- `descriptorVersion` 是整数；当前只接受 `1`。
- 任何不兼容变更（删除字段、改变语义、改变范围语法）都必须升版本，并提供显式迁移。
- 新增可选字段也意味着旧 SDK 会拒绝未知字段，因此同样需要版本策略；不要偷偷加字段。
- `requiredFeatures` 是能力协商：未知 token 直接拒绝，不会“忽略后继续”。

## 6. 锁迁移

1. 用新内容集合重新运行中央 CLI，生成新 `merge-lock.json`；
2. 用 `verify_lock` 校验；
3. 对比 `resolvedOrder`、`selected[].artifactSha256`、`exclusiveGroups`、`registrations`；
4. 记录旧/新 fingerprint；
5. 如果任何 Mod 的绑定变化，按其 stable ID 迁移声明，而不是批量改常量。

不要手工编辑锁。锁是输出，不是输入。

## 7. 兼容性矩阵（内容 Mod 视角）

| 你的 Mod 使用了 | 兼容性 |
| --- | --- |
| `MOD_ID` + `descriptor()` + `register()` | 与 `weapon-extension-sdk-v1` 兼容 |
| `AssetOperation` 词汇 | 与 v1 合并器兼容 |
| `replace-asset` 改原版 | **不兼容**（拒绝） |
| `add-cooked-asset` / `add-grip-row` | **不兼容**（`OPERATION_UNSUPPORTED`） |
| 硬编码 gun_type/行号 | 脆弱；锁变化即漂移 |
| 合成描述符 | 仅离线计划 |
| 武器研发/许可证/拥有数组 | 与当前政策冲突（`WEAPON_RESEARCH_PRESENT` 等） |
| GUI v2 字段 | 未定稿；可能变更 |

## 8. 已弃用/禁止的做法

| 做法 | 状态 | 替代 |
| --- | --- | --- |
| 对原版资产 `replace-asset` | 禁止 | 行/字段操作 |
| `add_cooked_asset` | 不支持 | 等“新资产/变换执行器”，或标 `BLOCKED` |
| 用 Pak 成员 SHA 当基线 | 错误 | 原版 JSON 基线 SHA |
| 内容 Mod 覆盖原版通用 UI | 禁止 | 只声明，中央编译器统一构建 |
| 武器研发/购买许可证 | 撤销 | 武器默认解锁 |
| 把降噪/运动散布写成 data row | 拒绝 | runtime hook，未证明前阻断 |
| 手改锁/策略 JSON | 禁止 | 重新构建 |

## 9. 版本记录建议

每个发布产物至少记录：

```text
modId, version, build
artifact.sha256（最终产物）
descriptor_sha256（声明内容）
lock fingerprint（该 Profile）
status（OFFLINE_PLAN / COOKED_STATIC_PASS / PUBLISHED_GAME_PASS）
人工验收记录（如果有）
```

这样即使 SDK 升级，也能回答“这个 Mod 当时到底基于什么”。