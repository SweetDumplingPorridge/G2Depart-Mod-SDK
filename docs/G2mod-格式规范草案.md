# G2mod 分发格式规范草案（v1）

> 状态：**协议草案**；用于实现评审，尚未对外发布，也未开发解析器。  
> 日期：2026-11-20  
> 目标：G2Depart v1.0.52，UE4.27，Pak V11  
> 上游方案：[G2Mod 管理器项目设计](G2Mod管理器-项目设计.md)  
> 事实依据：[G2Mod 管理器调查](G2Mod管理器-调查.md)

## 1. 定位与范围

`.g2mod` 是**给外部管理器读取的 Mod 分发容器**，不是 UE4 引擎本身能够直接加载的文件。管理器读取元数据、校验包内容、解析版本／依赖／冲突，最后将启用 Mod 的资产集中打成**一个** `G2Mods_P.pak`。游戏只看到最终生成的 Pak。

草案 v1 仅定义静态 cooked-asset Mod。它不支持可执行安装脚本、插件 DLL、游戏内 Lua、动态挂载、UE4SS 注入、在线更新接口、资产删除指令或自动字节码合并。

术语：

- **Mod ID**：跨版本保持不变的逻辑标识。
- **Mod Version**：供兼容性与依赖表达的 SemVer，例如 `0.1.0`。
- **Build**：同一版本内部构建修订，例如 `r29`；不是版本范围比较依据。
- **Artifact**：一次精确发布的 ZIP/Pak 字节内容，以 SHA256 确定身份。
- **Payload**：容器内待读取的 cooked Pak；一个 Mod 可包含一个或多个。
- **Profile**：管理器中启用哪些 Mod／版本与相对顺序的配置。
- **Owner**：最终合并输出中某个逻辑资产组的内容来源。
- **Asset Group**：同一 cooked UE 包对应的 `.uasset`、`.uexp`、`.ubulk`、`.uptnl` 等配套文件集合。

## 2. 物理容器

文件扩展名固定为 `.g2mod`，内容为 ZIP（UTF-8 文件名、`/` 分隔）。建议结构：

```text
PTRD41-0.1.0-r29.g2mod
├── g2mod.json                     # 唯一、必需，UTF-8 无 BOM
├── payload/
│   └── G2_PTRD41_r29_P.pak       # 必需，既有 UE4 cooked 产物
└── docs/
    └── ATTRIBUTION.md            # 可选，列入 files 清单并校验
```

约束：

1. `g2mod.json` 位于 ZIP 根目录，且只能有一个。
2. `files` 必须穷尽所有**其他**归档文件；每项有相对路径、字节长度和 SHA256。`g2mod.json` 不放入自己的 `files`，以避免自引用哈希。
3. `payloads[].path` 必须能在 `files` 中找到。任何未列入 `files` 的非元数据文件都拒绝安装。
4. 不接受 `..\`／`../` 路径跳转、绝对路径、盘符、UNC、特殊设备名、符号链接、ZIP 条目名歧义、大小写折叠后重复的路径。
5. 解压前检查条目个数、压缩后／解压后尺寸、压缩比和嵌套深度等资源预算；超限拒绝并记录原因；预算作为管理器配置项，不从包内读取。
6. 包内文件不得覆盖容器外文件，也不得由包内容指定游戏安装路径。
7. 任意扩展的文档／图像可以作为附件，但不获得任何执行权限；v1 不解释脚本入口。
8. 容器 ZIP 条目的 CRC32 **不代替 SHA256**；最终入库前必须逐字节验证 `files`。
9. 路径必须使用不含 NUL 的普通 UTF-8 字符，建议 NFC 标准化；目录名大小写变化不能产生第二份逻辑文件。

## 3. 元数据模型

下列是供实现者使用的协议字段说明。**必需**字段缺失则拒绝导入；**可选**字段缺失按本文约定解释。

| 字段 | 类型 | 必需 | 语义 |
| --- | --- | --- | --- |
| `formatVersion` | integer | 是 | 本规范取 `1`，不支持的主版本拒绝 |
| `id` | string | 是 | Mod 的稳定小写 ID |
| `name` | string | 是 | 展示名，非依赖键 |
| `version` | string | 是 | SemVer 三段版本，可有预发行标签 |
| `build` | string | 否 | 可读构建修订号，不参与依赖比较 |
| `description` | string | 否 | 简介 |
| `authors` | string[] | 否 | Mod 发布者；不能代替资产原作者归属 |
| `license` | string | 否 | Mod 本体授权；省略表示**未知** |
| `target` | object | 是 | `gameId`、`gameVersion`、`engineVersion`、`pakVersion` |
| `dependencies` | object[] | 否 | Mod 依赖（默认为空） |
| `incompatibilities` | object[] | 否 | 明示无法共存的 Mod（默认为空） |
| `loadAfter` | string[] | 否 | 存在时优先在这些 Mod 之后装配 |
| `loadBefore` | string[] | 否 | 存在时优先在这些 Mod 之前装配 |
| `payloads` | object[] | 是 | 至少一个 `type=pak`、`path` |
| `files` | object[] | 是 | 除 `g2mod.json` 外全部归档文件的大小、哈希 |
| `requiredFeatures` | string[] | 否 | 所需管理器扩展功能，不支持则拒绝 |
| `extensions` | object | 否 | 第三方扩展字段，不影响 v1 核心解释 |

### 3.1 ID、名称与版本

- `id` 正则建议 `^[a-z0-9][a-z0-9._-]{2,127}$`，发布后稳定。建议 `publisher.modname` 或反向域名式；显示名变更不影响 ID。
- 不允许两个大小写写法视作不同 Mod。`id` 冲突视为同一逻辑 Mod 的版本变体。
- `version` 必须符合 SemVer 2.0.0 的 `MAJOR.MINOR.PATCH[-prerelease][+buildmetadata]`。依赖比较不使用 `build`；SemVer `+buildmetadata` 也不参与优先级比较。
- v1 版本范围语法限定为 `*`、`==1.2.3`、`>=1.2.3`、`>1.2.3`、`<=1.2.3`、`<1.2.3`，多个条件以空格连接表示逻辑 AND，例如 `>=1.2.0 <2.0.0`。不要在解析器未实现前宣称支持 `^`、`~`、`||`。
- 预发行版比较使用标准 SemVer 优先级；默认稳定版依赖范围不隐式包含预发行版，除非版本范围明确包含相应预发行条件。
- `build` 例如 `r29` 仅作为人类可读修订标签。仓库实际识别以 `(id, version, artifact SHA256)` 为准。

### 3.2 target

```json
"target": {
  "gameId": "g2depart",
  "gameVersion": ">=1.0.52 <1.0.53",
  "engineVersion": "4.27",
  "pakVersion": "V11"
}
```

- `gameId` 必须匹配管理器登记的游戏标识。
- `gameVersion` 使用上文比较表达式，但对象是游戏发行版本，不是 Mod 版本。不得仅凭 UE4 版本推断游戏版本兼容。
- `engineVersion` 和 `pakVersion` 是精确目标标记（v1 只允许已验证的 UE4.27／V11 组合），与 `gameVersion` 独立。
- 若游戏版本无法识别，管理器显示未知并阻止默认自动应用；允许在开发／专家模式中显式确认风险，但报告必须留痕。
- 解析器以实际 `repak info` 返回的 Pak 版本为准，不盲目信任 JSON。
- v1 对未明确支持的引擎版本、加密 Pak、IoStore 输出一律不宣称兼容。

### 3.3 dependencies

```json
"dependencies": [
  {
    "id": "community.example.lib",
    "version": ">=1.2.0 <2.0.0",
    "kind": "required"
  },
  {
    "id": "community.example.ui",
    "version": ">=0.3.0",
    "kind": "optional"
  }
]
```

- `id`、`version`、`kind` 必填；`kind` 仅为 `required` 或 `optional`。
- `required` 缺失、被禁用、版本不满足，构建阻断，并列出全部下游受影响 Mod。
- `optional` 缺失不阻断；如果该 Mod 已启用且版本不满足，报兼容性警告，并要求确认是否保留组合；不擅自更新。
- 必需依赖暗含 `依赖者必须晚于依赖项` 的排序约束。
- 同一 profile 一个 Mod ID 最多启用一个版本。多 Mod 对同一依赖的版本约束必须可同时满足，否则给出冲突证据。
- v1 不支持在线依赖安装、虚拟提供能力 `provides`、自动替代 Mod 选择。

### 3.4 incompatibilities

```json
"incompatibilities": [
  {
    "id": "community.incompatible.example",
    "version": "*",
    "reason": "Both replace the same runtime logic"
  }
]
```

- 任一已启用 Mod 满足 `id`／`version` 时即为硬性组合冲突，不能靠顺序或资产组锁定绕过。
- `reason` 可选，展示给用户，不作为程序逻辑。
- 不兼容属于作者声明；它与实际 Pak 成员路径重叠是两个不同维度。路径不重叠也可能语义冲突。

### 3.5 loadAfter／loadBefore

```json
"loadAfter": ["community.example.lib"],
"loadBefore": ["community.example.cosmetics"]
```

- 只对**当前已启用**的匹配 ID 生效；缺席的顺序建议不自动安装、不阻断。
- 依赖产生的硬顺序与显式相对顺序共同进入拓扑图；若形成环则阻断并报告具体边。
- 管理器保留用户偏好顺序并在合法拓扑序中尽量满足；最终次序以 `profile.lock.json` 记录为准。
- 该顺序控制的是**最终单 Pak 的资产所有权决议**，不在引擎侧创建多个同级挂载包。

### 3.6 payloads／files

```json
"payloads": [
  {
    "type": "pak",
    "path": "payload/G2_PTRD41_r29_P.pak"
  }
],
"files": [
  {
    "path": "payload/G2_PTRD41_r29_P.pak",
    "size": 22565481,
    "sha256": "882557cb493999272bbd300768dad8be391dd7d0424af87b2c5e40d425e2a7bc"
  }
]
```

- `payloads` 为非空数组，v1 的 `type` 只允许 `pak`；路径必须与 `files` 对应。
- `files` 中每个 `path` 唯一，`size` 为非负整数，`sha256` 是 64 位小写十六进制。
- `payload` 可以含多个 Pak，但逻辑仍归属同一个 Mod；同一 Mod 的两个 Pak 若提供相同资产组却不同内容，属于**Mod 内部定义冲突**，默认拒绝，不能用 ZIP 文件枚举顺序判决。
- 包内 Pak 必须是当前可解析的 UE4 V11 cooked Pak。索引条目映射到 `G2_depart/Content/...` 并进行路径检查。
- 推荐 payload Pak 内 mount point 为 `../../../`。即使来源位置不同，管理器仍需确认其逻辑成员映射，并以**最终输出包**的 `../../../` 重新打包；不得通过将原 Pak 放入子目录隐式改变虚拟资产路径。
- `files` 只描述 ZIP 内的文件；管理器另行生成**Pak 条目级** `owners.json`／SHA256 清单。两级清单不能相互替代。
- 拆包后如果无法证明 cooked 资产组的配套文件完整且同源，就拒绝构建。

## 4. 实际样本：PTRD-41 r29

以下 JSON 是**用于本地测试的可解析 manifest 示例**，使用当前 `dist/PTRD41` 中 r29 的实际 Pak 大小和 SHA256，不代表原作者已经采用该 Mod 版本号或授权许可。封装成 `.g2mod` 前应由发布者确认 `authors`、`license` 与第三方素材说明。

```json
{
  "formatVersion": 1,
  "id": "local.ptrd41",
  "name": "PTRD-41 主武器（本地测试）",
  "version": "0.1.0",
  "build": "r29",
  "description": "用于验证版本、加载顺序与合并覆盖层的测试 Mod。",
  "target": {
    "gameId": "g2depart",
    "gameVersion": ">=1.0.52 <1.0.53",
    "engineVersion": "4.27",
    "pakVersion": "V11"
  },
  "dependencies": [],
  "incompatibilities": [],
  "loadAfter": [],
  "loadBefore": [],
  "payloads": [
    {
      "type": "pak",
      "path": "payload/G2_PTRD41_r29_P.pak"
    }
  ],
  "files": [
    {
      "path": "payload/G2_PTRD41_r29_P.pak",
      "size": 22565481,
      "sha256": "882557cb493999272bbd300768dad8be391dd7d0424af87b2c5e40d425e2a7bc"
    }
  ]
}
```

本例 `id=local.ptrd41` 和 `version=0.1.0` 是**管理器测试标签**，不是对原版 `r29` 的正式发布编号。没有 `license` 不等于公共领域；现有 PTRD 模型素材是 CC BY 4.0，但这不能自动替整个 Mod 授权。

`r29` 有 89 个 Pak 条目；与 `r28` 的历史运行结论不同，不能因为哈希有效就推断已经完成游戏行为验收。实际包装时必须把 `r29` Pak 与上面 `files` 声明保持完全一致，否则拒绝导入。

## 5. Legacy Pak 导入规则

没有 `.g2mod` 外层描述的 `.pak` 可以进入“Legacy／未声明兼容性”工作流，但不能自动当作正式 G2mod：

1. 读取包元信息、Pak 内路径和哈希；判断 V11／Zlib、相对挂载点、游戏资产路径是否合法。
2. 在 UI 中要求用户为本地库记录指定 `id` 与展示名；可以指定本地版本标签或采用管理器明确标示的未知版本状态（不得伪称兼容）。
3. 不臆造作者、依赖、冲突和版权归属。显式显示“依赖未知、版本范围未知”。
4. 如果包中只有可疑或无法识别的成员、存在不完整资产组，拒绝参与合并；建议作者重发合规包。
5. Legacy 导入产生的本地适配清单必须与原始 Pak SHA256 绑定；用户替换文件后重新审查。

## 6. 冲突与来源映射（不属于分发协议）

分发包作者可以声明 `incompatibilities`、`loadAfter`／`loadBefore`，但**资产冲突的最终获胜者**属于管理器 profile 数据，不应写死在 Mod 发行文件里。

```json
{
  "ownersSchemaVersion": 1,
  "gameId": "g2depart",
  "profileId": "default",
  "items": [
    {
      "assetGroup": "G2_depart/Content/WeaponFactory/Z_GunType_Enum/00_gun_type",
      "winner": {
        "id": "local.ptrd41",
        "version": "0.1.0",
        "build": "r29"
      },
      "overridesBaseGame": true,
      "losers": [],
      "members": [
        {
          "path": "G2_depart/Content/WeaponFactory/Z_GunType_Enum/00_gun_type.uasset",
          "sha256": "7a67590c7c9eac5032bd5ee79ef729e99ea47780cdeff21a288b64ef76fe4be2"
        }
      ]
    }
  ]
}
```

以上为**示意结构**；实际 `owners.json` 应对全部获胜资产组及配套成员生成清单。`overridesBaseGame` 以基础包路径索引判定。示例中只展示一个成员，不代表该逻辑资产无需其他 sidecar 文件。

最终合并包不能区分原始资产来源，所以 `owners.json`、`profile.lock.json` 和构建报告是必需的**管理器生成产物**，不随意从作者包继承。

## 7. 兼容性、扩展与迁移

- v1 的 `formatVersion` 是整数 1。未来不兼容变更提升到 2，旧客户端拒绝。兼容的新展示字段可加入 `extensions`。
- 解析器不得将未知字段误作已支持功能；未知 `requiredFeatures` 必须拒绝，不允许忽略后继续构建。
- 读取 JSON 需限制最大长度／嵌套深度并拒绝重复键，以免不同解析器对同一 manifest 有不同理解。
- 保留原始 manifest 与导入哈希用于审计，库内规范化格式另存，不能就地覆写作者的原始包。
- 格式迁移器必须是显式、可测试、可回退的纯数据变换；升级后旧版本副本保留。
- 支持本地锁定清单固定 `id + version + artifactSha256`；即使远端今后出现同名同版本不同文件，也不得静默更新。

## 8. 协议测试清单

| 编号 | 输入 | 预期 |
| --- | --- | --- |
| F01 | 合法样本 JSON + 与 SHA 一致的 r29 Pak | 通过导入和包版本检测 |
| F02 | `formatVersion` 未知 | 拒绝，提示支持的版本 |
| F03 | 缺少 ID／版本／target／payloads／files | 拒绝并精确指出字段 |
| F04 | SHA256／size 与归档内容不符 | 拒绝 |
| F05 | ZIP 重复文件名、路径穿越、ZIP bomb | 拒绝、无目录外写入 |
| F06 | JSON 重复 key、非法 UTF-8 | 拒绝 |
| F07 | 两个 payload 对同一资产有不同内容 | 拒绝内部歧义 |
| F08 | 同一 Mod 的两个 SemVer 版本 | 可并存，仅一版本激活 |
| F09 | 版本约束满足／不满足 | 解析正确／阻断 |
| F10 | 依赖循环或不可共存声明 | 阻断、输出具体图边 |
| F11 | 大小写仅有差异的资产路径 | 不静默合并，报告歧义 |
| F12 | 不支持的 `requiredFeatures` | 拒绝导入或应用 |
| F13 | 旧 Legacy Pak | 仅在用户补充本地身份后入库，标记未知 |
| F14 | Mod 资产组出现一半来自其他 Mod | 拒绝构建，不产出损坏 Pak |
| F15 | 同一 ID／version 但两份不同 artifact hash | 分叉警告，不能覆盖旧记录 |

## 9. 作者打包建议

1. 使用 UE4.27.2 SDK Cook 资产，构建 V11/Zlib Pak；对打包结果做 `repak info`／`list`／逐成员哈希回读。
2. 让资源路径与游戏原始资产路径对应。替换现有资产时，必须自带完整且匹配的 cooked 资产组。
3. 发布本体 `version` 与实际 `build`。不要只把文件名中的 `r29` 当作依赖版本。
4. 当 Mod 依赖某个共享库、数据表或其他 Mod 的版本时写明 `dependencies`；已知不兼容则写 `incompatibilities`。
5. 不把多个已经打包的 `*_P` 直接扔到游戏目录尝试“按加载先后覆盖”；由管理器生成唯一最终 Pak。
6. 保留第三方资产许可和署名，说明包含哪些原版 cooked 资产的替换版本。
7. 至少在 G2Depart v1.0.52 隔离副本测试安装、运行、卸载恢复后再发布“已验证”标签。

---

## 开发者备注

本文为**供首版实现的协议提案**，不是已经存在的社区标准。下一个可执行步骤是为本规范生成 JSON Schema、manifest 校验器、Legacy 适配器和最小 `PTRD41-r29.g2mod` 测试包；再将此规范与 [项目设计文档](G2Mod管理器-项目设计.md) 中的 T01–T22、F01–F15 对应起来。不要在未实现依赖求解和资产组完整性验证时宣称支持所有字段。
