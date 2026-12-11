# 09 · 示例 Mod 逐行讲解

> 对象：[`examples/sdk_developers/simple_weapon/mod.py`](../../examples/sdk_developers/simple_weapon/mod.py)
> **它是 registry-only demo，不是可玩武器。** 本篇解释它能证明什么、不能证明什么，以及如何继续。

## 1. 文件

```text
examples/sdk_developers/simple_weapon/
  mod.py       # MOD_ID + descriptor() + register()
  README.md    # 运行方式与边界
```

## 2. 逐段解释

### 2.1 模块头

```python
MOD_ID = "sdk.demo.simple_weapon"
```

- 稳定 ID，符合 `^[a-z0-9][a-z0-9._-]{2,127}$`；
- 发布后不应改变；
- 描述符 `id` 必须与它完全相同。

### 2.2 产物身份

```python
def _artifact_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
```

- 这只是 demo 身份：对 `mod.py` 自身取 SHA；
- 真实发布时必须替换为最终分发产物的 SHA；
- 它不是描述符 JSON 的哈希，也不是 Pak 成员的哈希。

### 2.3 描述符

```python
def descriptor() -> dict:
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": "Simple Weapon (registry-only demo)",
        "version": "0.1.0",
        "build": "demo-1",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": _artifact_sha256()},
        "requiredFeatures": ["offline-descriptor.v1", "registrations"],
    }
```

- `descriptorVersion` 只能是 `1`；
- `target` 四字段齐全，且是 v1 支持的组合；
- `artifact.sha256` 是 64 位小写十六进制（真实 SHA 天然满足）；
- 没有物理容器字段（`files`/`payloads` 等）。

### 2.4 注册

```python
def register(registry) -> None:
    from frameworks.weapon_framework import UIExtension, Weapon

    weapon_id = MOD_ID + ".weapon"

    registry.register_weapon(
        Weapon(
            id=weapon_id,
            owner=MOD_ID,
            properties={
                "display_cn": "示例武器（仅注册）",
                "display_en": "Simple Weapon (registry only)",
                "status": "OFFLINE_PLAN",
                "slots": [],
            },
            category="pistol",
            tags=("pistol", "demo"),
        )
    )

    registry.register_ui_extension(
        UIExtension(
            mod=MOD_ID,
            kind="weapon",
            registration_id="ui.weapon." + MOD_ID,
            weapon_id=weapon_id,
            display_cn="示例武器（仅注册）",
            display_en="Simple Weapon (registry only)",
            priority=100,
            status="OFFLINE_PLAN",
            detail={"note": "registry-only demo; not playable; no cooked assets"},
        )
    )

    registry.register_behavior(
        MOD_ID,
        weapon_id,
        MOD_ID + ".runtime_playability",
        adapter="NOT_IMPLEMENTED",
        status="blocked",
    )
```

要点：

- `weapon_id` 与 `MOD_ID` 都是稳定 ID；
- `UIExtension` 的 `gun_type/data_row/select_row` 都是 `None`，交给分配器；
- `slot` 留空，表示没有配件槽；
- `register_behavior(..., status="blocked")` 如实表示“没有运行时实现”，而不是假装 `runtime-verified`；
- **没有** `AssetOperation`，所以不会碰任何原版资产；
- **没有** `register_origin`，因为加载器会自动注册 `Origin`。

## 3. 加载器看到什么

在仓库根执行：

```text
python -c "from sdk.weapon_extension_sdk import OriginalAssets, load_module; p=OriginalAssets('research/PTRD/json'); m=load_module('examples/sdk_developers/simple_weapon/mod.py', p, allow_synthetic_descriptor=False); print(m.status, m.descriptor_source, len(m.ui_extensions), m.error_code)"
```

预期：

```text
PARTIAL module 1 None
```

原因（`load_module` 的判定）：

- 描述符来自 `module`，不是 synthetic；
- `register` 可调用；
- 但 `registry.asset_operations` 为空，且 `operations()` 返回 `None`；
- 因此 `status = "PARTIAL"`。

这不是错误，但发布门禁不应把它当作 `OK`。

## 4. 中央 CLI 看到什么

```text
python scripts/r7_sdk_merge.py --mods examples/sdk_developers/simple_weapon --original research/PTRD/json --dry-run
```

关键点：

- 只有这一个模块时，UI 分配器会临时给出 gun_type/行号/case；
- 这些编号属于**本轮计划**，不是稳定契约，不能抄进真实 Mod；
- 分配器还会生成 `gun_enum` 的 `enum-insert` 与 `gun_select` 的 `clone-row`（中央 UI 操作）；
- 但**没有** `gun_data` 行，因为没有 Mod 声明它；
- 状态仍是 `OFFLINE_PLAN`，`COOKED_STATIC_PASS`/`PUBLISHED_GAME_PASS` 都是 `not-run`。

这就是为什么示例必须叫“registry-only”：它能让管线跑通，但不能让游戏里出现一把能用的枪。

## 5. 怎样继续成真实 Mod

### 5.1 加一个真实的 `gun_data` clone-row

下面的 `"21"` 只是示例值，不是稳定编号；真实 Mod 应从锁/分配器得到目标行，或在单 Mod 场景中显式声明并接受冲突检测。

```python
from frameworks.weapon_framework import AssetOperation

def register(registry) -> None:
    registry.register_asset_operation(
        AssetOperation(
            mod=MOD_ID,
            asset="gun_data",
            op="clone-row",
            row="21",
            value={
                "from": "6",
                "overrides": {"gun_damage": 600.0},
            },
            source_sha256=registry.source_sha("gun_data"),
            precondition={"rowAbsent": True},
            merge="exclusive",
            status="OFFLINE_PLAN",
        )
    )
```

注意：

- `registry.source_sha("gun_data")` 依赖加载器挂上的 resolver；独立测试要先 `registry.set_source_sha_resolver(provider.sha_resolver)`；
- `precondition.rowAbsent` 防止重复插入；
- 这只是数据行，仍然没有网格/动画/分发。

### 5.2 加 UI 意图

```python
from frameworks.weapon_framework import UIExtension

registry.register_ui_extension(
    UIExtension(
        mod=MOD_ID,
        kind="weapon",
        registration_id="ui.weapon." + MOD_ID,
        weapon_id=MOD_ID + ".weapon",
        display_cn="示例武器",
        display_en="Example Weapon",
        status="OFFLINE_PLAN",
    )
)
```

不要写 `gun_type=...`；让分配器决定。

### 5.3 还缺什么

| 层 | 是否具备 |
| --- | --- |
| 稳定身份 | 有 |
| 描述符/版本/产物 SHA | 有（demo 身份） |
| `gun_data` 行 | 需要补 |
| 选择行/信息行/图标 | 需要补 |
| 武器网格/材质/骨骼/动画 | 没有 |
| 武器 Actor 蓝图/开火/换弹/分发 | 没有 |
| GUI 控件/HUD/菜单绑定 | 没有 |
| 可执行 Pak | 没有（本 SDK 不构建） |
| 运行期注册/热加载 | 不支持 |

## 6. 状态诚实表

| 声明 | 这个示例 |
| --- | --- |
| `OFFLINE_PLAN` | 可以（加载/计划） |
| `COOKED_STATIC_PASS` | 不可以（没有 Cooked 资产） |
| `PUBLISHED_GAME_PASS` | 不可以（没有游戏验收） |
| “可玩武器” | **不可以** |

如果示例被复制成真实 Mod，请把名字和文档里的“demo/registry-only”改成真实能力描述；不要把 demo 的 `PARTIAL` 包装成成功。