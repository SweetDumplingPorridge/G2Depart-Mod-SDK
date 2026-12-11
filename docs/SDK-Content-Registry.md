# SDK 内容注册表

离线注册表 API 已可用。游戏版本适配器分阶段接入。

本文描述离线注册表 API 与管理器的内容锁校验。运行时声明见各内容适配器。

## 启用配置的依赖预检

必要前置用 Mod ID 和语义版本范围声明，例如 `{"id":"example.equipment-alpha","version":">=0.1.0 <0.2.0","kind":"required"}`。仓库可保留同一 ID 的不同版本，一次启用配置只能选一份。预检校验物理容器的文件哈希，确认配置用户实际选的是哪份包，再按依赖拓扑排列。缺包、版本不符和重复 ID 均阻断整个配置。缺少可选前置时返回提示。

在管理器目录所在工程运行以下命令。它只输出选中 ID、版本、哈希和解析顺序，供托管启用作为前置校验。

```powershell
python -B -m manager.g2mod_manager.cli check-profile <Alpha.g2mod> <Beta.g2mod> --game-version 1.0.52
```

同一套解析器也用于 SDK 构建。以装备为例，跨作者配件还必须显式声明对目标枪械所属 Mod 的必要依赖。[装备示例](SDK-Equipment.md)

托管混合构建回执可携带 `contentLock`。安装和启动前复查时，管理器重新读取参与融合的包，核对包哈希、活跃内容 ID、冻结槽位和墓碑指纹，并将通过校验的锁记入激活回执。历史回执可继续使用。逐世界记录及比较 Profile 属于存档层。

## 描述符 Descriptor

```json
{
  "descriptorVersion": 1,
  "id": "author.alpha",
  "name": "Alpha Pack",
  "version": "1.0.0",
  "target": {
    "gameId": "g2depart",
    "gameVersion": ">=1.0.52 <1.0.53",
    "engineVersion": "4.27",
    "pakVersion": "V11"
  },
  "artifact": {"sha256": "<64 位小写十六进制>"},
  "registrations": [
    {"id": "author.alpha:weapon/name", "kind": "weapon", "detail": {}}
  ]
}
```

| 字段 | 约束 |
| --- | --- |
| `descriptorVersion` | 整数 `1` |
| `id` | 小写 modId，正则 `[a-z0-9][a-z0-9._-]{2,127}` |
| `name` | 展示名，不做正则限制 |
| `version` | 语义版本，如 `1.0.0` |
| `target` | 目标档，下列值均为示例 |
| `target.gameId` | `g2depart` |
| `target.gameVersion` | 区间表达式，示例 `>=1.0.52 <1.0.53`，不是唯一合法值 |
| `target.engineVersion` | `4.27` |
| `target.pakVersion` | `V11` |
| `artifact.sha256` | 64 位小写十六进制 |
| `registrations` | 数组，允许为空 |

`artifact.sha256` 在生产环境由真实 artifact 字节计算。文档与示例中的哈希只是占位 fixture，仅用于让 Python 跑通，不代表可信签名。

`registrations` 为空数组是合法 mod，表示不贡献内容。

## ContentID

格式 `<modId>:<kind>/<name>`。

- `modId` 取平台 modId 的小写规范形式，正则 `[a-z0-9][a-z0-9._-]{2,127}`。
- `kind` 属于 `character`、`weapon`、`attachment`、`talent`、`daily-quest`、`talent-tree`、`world-state`。旧容量配置可省略后两个可选种类，此时对应种类不可分配。[独立技能树接口](SDK-Talent-Trees.md) · [世界状态接口](SDK-Runtime-v1.md)
- `name` 是本地段，正则 `[a-z0-9][a-z0-9_-]{0,63}`，与描述符展示名无关。
- 不同 modId 可共用同一本地名，二者是不同 ContentID。
- 同一 modId 下同一 `kind` 与 `name` 组合只能出现一次。

## 配额 limits

`limits` 必须同时包含五个基础键，可加入独立技能树与世界状态上限。值均为正整数。

| 键 | 含义 |
| --- | --- |
| `character` | 角色上限 |
| `weapon` | 武器上限 |
| `attachment` | 配件上限 |
| `talent` | 天赋上限 |
| `talent-tree` | 可选的独立技能树上限 |
| `daily-quest` | 每日任务上限 |
| `world-state` | 可选的世界状态上限。原生 int32 键成对使用，最大 `1073741823` |

超过配额直接拒绝，不做降级回退。

## API

```python
compile_registry(descriptors, limits, *, profile=None, previous=None) -> dict
```

- `descriptors` 描述符列表，整个列表为空时抛出 `DescriptorError`，`code` 为 `PROFILE_EMPTY`。
- `limits` 各内容种类上限的映射。
- `profile` 可选评审档位。
- `previous` 可选，上一次结果的 `contentLock`，用于延续槽位与墓碑。

描述符和解析失败会保留平台解析器的错误类型与错误码。内容与分配校验会抛出 `RegistryError` 或 `ContentLockError`，两者均继承 `ValueError`。

## 结果结构

```json
{
  "schema": "g2.content-registry.v1",
  "resolution": {},
  "contentLock": {
    "schema": "g2.content-lock.v1",
    "slots": {"author.alpha:weapon/rifle": 1},
    "tombstones": {"author.beta:weapon/rifle": 2},
    "fingerprint": "<64 位小写十六进制>"
  },
  "contents": {
    "author.alpha:weapon/rifle": {
      "kind": "weapon",
      "slot": 1,
      "detail": {"dataName": "WPN_AlphaRifle"},
      "provenance": {
        "modId": "author.alpha",
        "version": "1.0.0",
        "build": null,
        "artifactSha256": "<64 hex>",
        "descriptorSha256": "<64 hex>"
      }
    }
  },
  "fingerprint": "<64 位小写十六进制>"
}
```

- 顶层包含 `schema`、`resolution`、`contentLock`、`contents` 和 `fingerprint`。
- `resolution` 由既有平台解析器提供，示例不依赖其内部结构。
- `contentLock` 只有 `schema`、`slots`、`tombstones`、`fingerprint` 四个键。
- 顶层 `fingerprint` 覆盖除自身外的完整注册表。`contentLock.fingerprint` 覆盖其自身的槽位和墓碑文档。
- `contents` 的记录键固定为 `kind`、`slot`、`detail`、`provenance`。

## 规则

- ContentID 的命名空间必须与来源描述符 `id` 一致。
- `kind` 必须与 ContentID 中段一致，并配置该种类的上限。
- `detail` 必须是 JSON object，语义由独立适配器校验。
- 同一 ContentID 在 `previous` 中已有槽位时沿用原槽位，不重新分配。
- 内容消失后写入 `tombstones`，槽位保留到同一 ContentID 再次出现。
- 墓碑槽位不进入 `contents`，也不得作为 Unreal 运行时值发布，槽位号只是逻辑预约。

## 来源溯源 provenance

每个 `contents` 记录都带 `provenance`。

- `modId` 描述符 `id` 的小写规范形式。
- `version` 描述符 `version`。
- `build` 构建标识，允许为 `null`。
- `artifactSha256` 描述符 artifact 哈希，生产环境为真实字节哈希。
- `descriptorSha256` 规范化描述符字节的 SHA256。

## 示例

```python
from sdk.content_registry import compile_registry
from sdk.platform_sdk import DescriptorError

LIMITS = {
    "character": 8,
    "weapon": 16,
    "attachment": 32,
    "talent": 24,
    "daily-quest": 12,
}

TARGET = {
    "gameId": "g2depart",
    "gameVersion": ">=1.0.52 <1.0.53",
    "engineVersion": "4.27",
    "pakVersion": "V11",
}

def manifest(mod_id, display_name, sha, registrations):
    return {
        "descriptorVersion": 1,
        "id": mod_id,
        "name": display_name,
        "version": "1.0.0",
        "target": dict(TARGET),
        "artifact": {"sha256": sha},
        "registrations": registrations,
    }

# 占位哈希，仅供本示例运行
alpha = manifest("author.alpha", "Alpha Pack", "a" * 64, [
    {"id": "author.alpha:weapon/rifle", "kind": "weapon", "detail": {"dataName": "WPN_AlphaRifle"}},
    {"id": "author.alpha:weapon/smg", "kind": "weapon", "detail": {"dataName": "WPN_AlphaSmg"}},
])

beta = manifest("author.beta", "Beta Pack", "b" * 64, [
    {"id": "author.beta:weapon/rifle", "kind": "weapon", "detail": {"dataName": "WPN_BetaRifle"}},
])

beta_id = "author.beta:weapon/rifle"

# 启用
first = compile_registry([alpha, beta], LIMITS)
alpha_slot = first["contents"]["author.alpha:weapon/rifle"]["slot"]
beta_slot = first["contents"][beta_id]["slot"]
assert alpha_slot != beta_slot

# 停用 beta，把 first["contentLock"] 传入下一次
second = compile_registry([alpha], LIMITS, previous=first["contentLock"])
assert beta_id not in second["contents"]
assert second["contentLock"]["tombstones"][beta_id] == beta_slot

# 重新启用 beta，沿用 second["contentLock"]
third = compile_registry([alpha, beta], LIMITS, previous=second["contentLock"])
assert third["contentLock"]["slots"][beta_id] == beta_slot

# registrations 为空的 mod 合法
gamma = manifest("author.gamma", "Gamma Pack", "c" * 64, [])
empty = compile_registry([gamma], LIMITS)
assert empty["contents"] == {}

# 整个描述符列表为空触发 PROFILE_EMPTY
try:
    compile_registry([], LIMITS)
except DescriptorError as exc:
    assert exc.code == "PROFILE_EMPTY"
else:
    raise AssertionError("PROFILE_EMPTY not raised")
```

## 边界

- 示例只使用 `dataName` 这类数据名，语义化武器字段由独立适配器校验。
- Pak 打包、管理器与游戏侧接入待补，L5 待补。
- 注册表不生成 Unreal 运行时值。
- 与冻结 R72 路由的对比或迁移必须显式进行。

## 内容注册表编译

在工作目录运行以下命令，按当前配额编译一个或多个 `.g2mod` 归档。

```powershell
python -B -m manager.g2mod_manager.cli compile-registry --limits limits.json first.g2mod second.g2mod
```

将上次输出的 `registry.contentLock` 单独保存为 `lock.json`，再用 `--previous-lock lock.json` 延续分配和墓碑。`--game-version` 默认取 `1.0.52`。

`limits.json` 仅允许以下五个键，取值均为正整数

- `character`
- `weapon`
- `attachment`
- `talent`
- `daily-quest`

`.g2mod` 为 v1 ZIP，`g2mod.json` 位于归档根目录，格式见 [G2mod 容器格式](SDK-G2mod-Container.md)。

扩展声明片段如下，仅展示 `extensions` 部分

```json
"extensions": {
  "g2sdk": {
    "schema": "g2.sdk-content.v1",
    "registrations": [
      { "id": "author.alpha:weapon/rifle", "kind": "weapon", "detail": {} }
    ]
  }
}
```

`id` 中的 `author.alpha` 为作者命名空间，注册表按该前缀区分归属，不同作者不得复用他人命名空间。`detail` 为空对象 `{}` 只是注册表校验用的语法占位，不含任何数值语义。武器版本适配器要求提供完整参数，并使用可信资产。

成功时 stdout 输出 JSON，包含 `status` 为 `OFFLINE`、`deployable` 为 `false`、`registry`，以及 `artifacts`，其键为 modId，值为完整 ZIP 的 SHA-256。失败时以退出码 2 结束，并在 stderr 输出 JSON。

两个归档即使载荷字节完全相同，也各自保留独立的物理身份，不推断任何游戏或 pak 语义。

旧版 `inspect` 与 `merge` 命令与本命令相互独立。
