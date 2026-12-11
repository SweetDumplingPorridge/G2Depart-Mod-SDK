# G2mod 容器格式（v1 已验证接口）

本文列出当前管理器支持的 `.g2mod` v1 容器与清单。

## 1. 容器

- `.g2mod` 为 ZIP，压缩方法仅 Stored 或 Deflate。
- `g2mod.json` 位于归档根，UTF-8 无 BOM，JSON 不允许重复键。
- 禁止目录条目、脚本/可执行文件、链接、UNC/盘符/路径穿越、文件与目录别名、大小写路径别名、非 NFC 名称、重复文件。
- 路径最多 16 段。

## 2. 必需字段

- `formatVersion` 整数，必须为 `1`。
- `id` 规范小写，匹配 `[a-z0-9][a-z0-9._-]{2,127}`。
- `name` 字符串。
- `version` 严格 SemVer。
- `target` 固定如下。

```json
{"gameId":"g2depart","gameVersion":">=1.0.52 <1.0.53","engineVersion":"4.27","pakVersion":"V11"}
```

## 3. 可选字段

`build`、`description`、`authors`、`license`、`dependencies`、`incompatibilities`、`loadAfter`、`loadBefore`、`requiredFeatures`、`extensions`。

依赖项包含 `id`、`version` 与 `kind`。其中 `kind` 取 `required` 或 `optional`，`version` 可使用 `*` 或由比较运算符及空格组成的范围，支持 `==`、`>=`、`>`、`<=`、`<`。

## 4. 文件清单

- `files[]` 必须逐项且完整覆盖除 `g2mod.json` 外的每个文件，不得遗漏或多余。
- 每项含 `path`、`size`、`sha256`；`sha256` 为恰好 64 位小写十六进制。
- `payloads[]` 不得为空，引用的名称必须与 `files[]` 完全一致。UE 资产载荷使用 `type: "pak"`，`path` 以 `.pak` 结尾。
- 纯日常声明包另支持 `type: "sdk-declarations"`，路径必须为 `payload/declarations.json`，且它必须是唯一载荷和唯一非清单成员。该文件为无 BOM、无重复键、有大小上限的 UTF-8 JSON，内容恰为 `schema` 和非空 `registrations`，必须与 `extensions.g2sdk` 一致。不可混入 Pak、脚本或其他文件。

示例中的 `size` 与 `sha256` 为占位值，请填入实际 Pak 的字节数与 SHA-256。

```json
{
  "formatVersion": 1,
  "id": "author.example",
  "name": "Example",
  "version": "1.0.0",
  "target": {
    "gameId": "g2depart",
    "gameVersion": ">=1.0.52 <1.0.53",
    "engineVersion": "4.27",
    "pakVersion": "V11"
  },
  "files": [
    {
      "path": "Content/Example.pak",
      "size": 1234,
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    }
  ],
  "payloads": [
    {"type": "pak", "path": "Content/Example.pak"}
  ]
}
```

## 5. 逻辑注册（`extensions.g2sdk`）

`compile-registry` 需要以下 `extensions.g2sdk` 字段值。将其放入容器根清单相应位置。

```json
{"schema":"g2.sdk-content.v1","registrations":[{"id":"author.example:weapon/example","kind":"weapon","detail":{}}]}
```

`detail` 取 JSON 对象。示例中的 `{}` 仅用于验证注册语法，实际内容的字段依类型与版本适配器而定。

纯日常声明的作者打包与集中构建见 [日常任务公开接口](SDK-Daily-Quests.md)。现有 Pak 资产包的验证规则保持；不能把纯声明 JSON 当作 Pak 交给旧的资产融合入口。

## 6. 限制默认值

压缩 256 MiB、未压缩 512 MiB、单成员 128 MiB、清单 1 MiB、成员数 4096、路径段 16、单成员压缩比 200。

## 7. 计算大小与摘要

```powershell
(Get-Item .\Content\Example.pak).Length
(Get-FileHash .\Content\Example.pak -Algorithm SHA256).Hash.ToLowerInvariant()
```

## 8. 编译内容注册表

```powershell
python -B -m manager.g2mod_manager.cli compile-registry --limits limits.json first.g2mod second.g2mod
```

管理器核验 ZIP 和 Pak 文件的大小、摘要及归档身份。输出包含声明数据和冻结编号。包成员语义、游戏内效果与启用状态另有独立检查。[内容锁与 CLI](SDK-Content-Registry.md)
