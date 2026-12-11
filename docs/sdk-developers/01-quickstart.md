# 01 · 10 分钟写出第一个 Mod

> 目标：从空目录开始，写出一个能被中央构建器发现的 `mod.py`，用真实 API 校验描述符，并跑通一次**离线** dry-run。
> 这一篇刻意不注册武器内容——先证明“发现 → 解析 → 计划”这条链路。真正注册武器/配件见 [09](09-sample-mod-walkthrough.md)。

## 前置条件

| 项 | 要求 |
| --- | --- |
| Python | 3.10+（只用标准库；测试用 pytest/unittest） |
| 工作目录 | 仓库根 `D:/G2Depart_ModVersion` |
| 原版基线 | `research/PTRD/json/` 已存在（中央构建器只读它） |
| 不启动游戏 | 本 SDK 的任何命令都不会启动 `G2_depart.exe` |

先确认你能导入 SDK（在仓库根执行）：

```python
from sdk.platform_sdk import DESCRIPTOR_VERSION, resolve_profile, verify_lock_fingerprint
from sdk.weapon_extension_sdk import SDK_VERSION, build_extension_plan
print(DESCRIPTOR_VERSION, SDK_VERSION)
```

## 第 1 步：建立目录与 `mod.py`

创建 `mods/hello_desc/mod.py`：

```python
"""最小描述符 Mod：不注册武器，只声明一个可被发现的包。"""

from __future__ import annotations

import hashlib
from pathlib import Path

MOD_ID = "sdk.hello.descriptor"


def _artifact_sha256() -> str:
    # 演示身份：声明文件自身的 SHA-256。
    # 真实发布时应替换为最终分发产物（例如 .g2mod/Pak）的 SHA-256。
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def descriptor() -> dict:
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": "Hello Descriptor",
        "version": "0.1.0",
        "build": "demo-1",
        "authors": ["you"],
        "license": "MIT",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": _artifact_sha256()},
        "requiredFeatures": ["offline-descriptor.v1"],
    }
```

要点：

- `MOD_ID` 必须匹配 `^[a-z0-9][a-z0-9._-]{2,127}$`。
- `descriptor()["id"]` 必须等于 `MOD_ID`，否则加载器返回 `MODULE_DESCRIPTOR_ID_MISMATCH`。
- `target` 四个字段都必须存在；v1 只支持 `g2depart` / `4.27` / `V11`。
- `artifact.sha256` 必须是 64 位**小写**十六进制，且不能是全零占位符。
- 不要把 `.g2mod` 的 `files`/`payloads`/`formatVersion` 放进描述符；会抛 `PHYSICAL_CONTAINER_FIELD`。

## 第 2 步：用真实 API 校验描述符

在仓库根执行一段脚本（或交互式 Python）：

```python
from sdk.platform_sdk import validate_descriptor

raw = {
    "descriptorVersion": 1,
    "id": "sdk.hello.descriptor",
    "name": "Hello Descriptor",
    "version": "0.1.0",
    "target": {
        "gameId": "g2depart",
        "gameVersion": ">=1.0.52 <1.0.53",
        "engineVersion": "4.27",
        "pakVersion": "V11",
    },
    "artifact": {"sha256": "a" * 64},
}
descriptor = validate_descriptor(raw)
print(descriptor.mod_id, descriptor.version.text, descriptor.descriptor_sha256())
```

`validate_descriptor` 返回不可变的 `ModDescriptor`；`descriptor_sha256()` 只由声明内容决定，不含时间戳或路径。

## 第 3 步：跑一次 dry-run

```text
python scripts/r7_sdk_merge.py --mods mods/hello_desc --original research/PTRD/json --dry-run
```

约束：`--out` 只能指向 `build/ReleaseProbe/R7/agent_d/` 之下（默认 `.../merge`），否则 CLI 直接拒绝。dry-run 不会写文件。

预期会看到（字段名与实际代码一致）：

- `discovery.real` 列出你刚写的 `mod.py`；
- `statuses.OFFLINE_PLAN = "pass"`（没有 blocker）；
- `statuses.COOKED_STATIC_PASS = "not-run"`；
- `statuses.PUBLISHED_GAME_PASS = "not-run"`；
- `mergedAssets = []`（本 Mod 没有资产操作）；
- `uiStatus = "OFFLINE_PLAN"`（没有 UI 注册项）。

模块本身会是 `PARTIAL`：只有描述符、没有 `register(registry)` 和资产操作。这是如实状态，不是错误。

## 第 4 步：不写文件地看模块诊断

```text
python scripts/r7_sdk_merge.py --mods mods/hello_desc --original research/PTRD/json --dry-run
```

如果要在非 dry-run 模式下留下诊断，可把 `--out` 指到默认目录：

```text
python scripts/r7_sdk_merge.py --mods mods/hello_desc --original research/PTRD/json
```

会生成：

| 文件 | 内容 |
| --- | --- |
| `merge-plan.json` | 报告正文：modules、mergedAssets、uiPlan、lock、blockers |
| `merge-lock.json` | 可持久化锁（含 `fingerprint`） |
| `ui-plan.json` | UI 分配计划（本示例为空分配） |
| `module-diagnostics.json` | 每个 `mod.py` 的 status/error/blocker |
| `r7-merge-report.md` | 人读摘要 |

## 第 5 步：加一行“能注册”的代码（可选）

把 `register` 加进 `mod.py` 即进入下一阶段，但**不要再加武器**——先从最小的注册开始：

```python
def register(registry):
    # 仅证明 register 被调用；不注册完整武器。
    registry.set_source_sha_resolver(lambda asset: "0" * 64)
```

注意：这个 resolver 返回全零 SHA，只能用于演示调用链；真正做资产操作时必须返回原版 JSON 基线的真实 SHA，否则会触发 `STALE_SOURCE_SHA`。

## 10 分钟检查清单

- [ ] `mods/hello_desc/mod.py` 可被 `discover_mod_paths` 发现。
- [ ] `descriptor()` 的 `id` 与 `MOD_ID` 相同。
- [ ] `validate_descriptor` 不抛异常。
- [ ] dry-run 输出 `OFFLINE_PLAN=pass`，且没有 `COOKED_STATIC_PASS`/`PUBLISHED_GAME_PASS` 被误标为通过。
- [ ] 没有把 `.g2mod` 物理字段混入描述符。
- [ ] 没有启动游戏、没有生成 Pak、没有部署。

下一步：

- 想真正注册武器/配件 → [03-weapons-and-attachments.md](03-weapons-and-attachments.md)
- 想理解加载优先级与状态 → [02-mod-manifest-and-loading.md](02-mod-manifest-and-loading.md)
- 想看完整示例讲解 → [09-sample-mod-walkthrough.md](09-sample-mod-walkthrough.md)