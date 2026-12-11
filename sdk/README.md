# G2Depart Mod Platform SDK

SDK 的静态核心读取 JSON 描述符，解析版本、依赖、互斥、注册和补丁冲突，输出确定性计划与锁指纹。

描述符解析器只处理离线数据。实机开发检查通过独立的 `sdk.devtools` 命令调用，默认关闭，需要显式传入 `--debug`。

蓝图和融合 Pak 的离线批次验证入口为 `python -B scripts/r72_verify_batch.py`。参见 [UE4.27.2 蓝图验证工作流](../docs/UE427-Blueprint-Workflow.md)。

> 物理 `.g2mod` 容器（`files[]`、`payloads[]`、Pak 字节、ZIP 安全限制）是另一层规范，见 [G2mod 容器格式](../docs/SDK-G2mod-Container.md)。本 SDK 会明确拒绝把物理容器字段混入离线描述符。

## 文件

| 路径 | 作用 |
| --- | --- |
| `sdk/platform_sdk.py` | 实现：描述符校验、SemVer/范围、依赖、拓扑、互斥、注册、补丁、锁 |
| `sdk/devtools.py` | Debug 开发工具入口，运行隔离实机检查并复核已有结果 |
| `sdk/build_modes.py` | R72 构建模式校验，拦截发行包中的探针资产 |
| `sdk/manifest.schema.json` | 离线描述符 JSON Schema（不是 `.g2mod` ZIP schema） |
| `tests/platform/test_sdk.py` | 70 个单元测试 + 35 个 subtest |
| `docs/ModSDK-接口规范.md` | API、错误码、锁结构 |
| `docs/Mod依赖与冲突解析.md` | 解析算法与冲突矩阵 |
| `docs/Mod系统-第三方开发者指南.md` | 第三方作者指南与检查清单 |

## Debug 开发工具

在仓库根目录列出可用探针。

```powershell
python -B -m sdk.devtools --debug list
```

| 探针 | 检查 | 游戏包 |
| --- | --- | --- |
| `research-budget` | 4,999、5,000 和 10,000 科研点下的扣费、解锁和重复购买 | 研发余额 Debug 包 |
| `research-popup` | 切换武器前后原生配件下拉的开、关和重开 | 下拉 Debug 包 |
| `legacy-magazine` | 旧档弹匣字段在游戏重写和重载后的有效值 | 带旧档夹具的普通隔离候选 |
| `ai-ammo-save` | 对照队友弹药记录和玩家存档哈希 | 已有的隔离运行目录，离线读取 |

构建目录须是 `build/ReleaseProbe/R72` 下的新目录。示例从仓库中已有的 R72 研发候选生成 Debug 包，并使用记录的隔离安装链生成启动和回滚入口。

```powershell
$candidate = 'build/ReleaseProbe/R72/my-debug-popup'
python -B -m sdk.devtools --debug build research-popup $candidate
python -B scripts/r72_feedback_playtest.py $candidate --research-popup-switch-followup --prepare
& "$candidate/Install-Isolated.cmd"
python -B -m sdk.devtools --debug run research-popup $candidate
& "$candidate/Rollback-Isolated.cmd"
```

下拉包的安装链需要隔离游戏当前挂载 `goal-research-row-stable-open`。余额包对应 `--research-budget-probe-followup`，前置包为 `goal-smg-save-load-boundary`。`run` 核对当前挂载的 Pak，自动启动隔离游戏并使用复制的存档。`research-budget` 默认运行三组，调试单组时可加 `--points 5000`。每次结果保存在候选的 `verification` 下。可用 `python -B -m sdk.devtools --debug verify research-popup <运行子目录>` 复核，下拉和余额均支持此命令。

队友弹药读回使用 `python -B -m sdk.devtools --debug verify ai-ammo-save <运行子目录>`。结果和前后存档哈希以 JSON 输出。退出码 0 表示快照一致且文件独立，1 表示检查失败，2 表示证据不足。此命令只读取已有测试证据，游戏射击和换弹需另外验证。

R72 的共享 Pak 打包脚本默认为 `release`，在清单写入 `buildMode`，拒绝 Debug 基线、保留的 `G2_R72_Probe` Pak 名和 Cooked 资产中保留的 `G2Probe` 名称。游戏内注入探针使用这些命名并显式选择 `debug`，开发工具入口统一要求 `--debug`。

## 作者环境检查

在能导入 `sdk` 模块的目录运行。将参数设为本机原版游戏目录、UE 安装目录和相应工具文件。

```powershell
python -B -m sdk.author_cli doctor --game-root <游戏目录> --ue-root <UE目录> --repak <repak.exe> --uassetgui <UAssetGUI.exe>
```

目录和工具也可分别通过 `G2_GAME_ROOT`、`UE427_ROOT`、`REPAK_PATH` 与 `UASSETGUI_PATH` 配置。可选的 Blender 路径使用 `--blender` 或 `BLENDER_PATH`。

检查结果为 JSON。默认核对 v1.0.54 官方补丁 Pak、原版主 Pak、UE4.27.2 和固定版本工具。`READY` 表示这些输入通过检查。1.0.54 混合构建命令见 [双包示例](../examples/mixed-1.0.54/README.md)。使用 `--game-version 1.0.52` 可检查未打补丁的历史基线。必需项失败时以退出码 2 返回所有失败项。

## 作者声明

```powershell
python -B -m sdk.author_cli init .\ExampleMod --id author.example --name "Example Mod"
python -B -m sdk.author_cli validate .\ExampleMod
```

`init` 在新的目录写入 `g2mod.source.json`。在该文件声明内容和依赖，再用 `validate` 检查语法、版本及 ContentID。实际资产构建、封装和实机验收有各自的阶段。

已烘焙的可信作者 Pak 可以封装为 `.g2mod`。在 `init` 或 `validate` 的 JSON 中读取 `assets.unrealRoot` 和 `assets.pakRoot`，将该 Mod 的 Unreal 资产放在对应目录。

```powershell
python -B -m sdk.author_cli package .\ExampleMod --pak .\ExampleMod.pak --output .\ExampleMod.g2mod --repak <repak.exe>
```

输出包含归档 SHA-256 和字节数，可按物理协议交给管理器校验。现有文件受到保护，输出路径须指向新文件。[容器格式](../docs/SDK-G2mod-Container.md)

## 快速开始

```python
from sdk.platform_sdk import (
    Profile, ExclusiveGroupRule, resolve_profile, verify_lock_fingerprint,
)

descriptors = [
    {
        "descriptorVersion": 1,
        "id": "community.example.camera-a",
        "name": "Camera A",
        "version": "1.0.0",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
        "exclusiveGroups": ["camera"],
        "registrations": ["weapon.camera"],
        "patches": [{"target": "row.8.damage", "op": "set", "value": 4500}],
    },
    # camera-b ...
]

profile = Profile(
    profile_id="default",
    game_version="1.0.52",
    exclusive_groups=(
        ExclusiveGroupRule("camera", "community.example.camera-a", "explicit A/B winner"),
    ),
)

plan = resolve_profile(descriptors, profile)
print(plan.order)
print(plan.fingerprint)
assert verify_lock_fingerprint(plan.lock)
```

不需要任何第三方依赖；Python 3.10+ 标准库即可。

## 核心语义

- **稳定 ID**：`^[a-z0-9][a-z0-9._-]{2,127}$`；一个 Profile 只能激活同一 ID 的一个版本。
- **SemVer 2.0.0**：`+build` 与 `build` 不参与比较。
- **范围**：仅 `*`、`==`、`>=`、`>`、`<=`、`<`，空格 AND；拒绝 `^ ~ || ,` 和裸版本。
- **prerelease**：稳定范围默认不包含 prerelease，除非范围中显式包含同核心 prerelease。
- **required 依赖**：缺失/被互斥排除/版本不满足 → 阻断，并列出所有下游受影响 Mod。
- **optional 依赖**：缺失仅警告；存在但版本不满足 → 警告并要求确认；不自动升级。
- **确定性拓扑**：入度 0 节点按 `(preferred_order 下标, Mod ID)` 取最小；输入顺序无关；成环报告具体路径与边。
- **A/B 互斥**：组内多成员必须显式 winner（也可在 `ExclusiveGroupRule.members` 中直接给出 Profile 级配对）；loser **整 Mod 排除**（顺序、注册、补丁、依赖、不兼容全部不生效）。保留 Mod 的 required 依赖指向 loser 时阻断。
- **注册 ID**：跨 Mod 大小写折叠冲突即阻断；成功后记录 artifact/descriptor SHA 等 provenance。
- **补丁**：
  - `set`：绝对值，多个不同值冲突；
  - `add`：可交换求和；
  - `multiply`：可交换求积；
  - `replace`：结构整体替换，独占；
  - `set` 不能与 `add/multiply` 混用；
  - `add + multiply` 使用固定 `(base + sum(adds)) * product(multiplies)`；
  - 未提供 base 时相对补丁保持 `resolved=false`，但仍进入锁；
  - 输出 `behaviorDescriptor` 描述合并行为。
- **锁指纹**：`sha256-canonical-json-v1`；键排序、无空白、拒绝 NaN/Infinity；覆盖除 `fingerprint` 外的全部字段；可用 `verify_lock_fingerprint()` 检测篡改。

## 物理层与离线层的隔离

```python
from sdk.platform_sdk import validate_descriptor, PhysicalContainerError

validate_descriptor({"formatVersion": 1, "files": [], ...})
# -> PhysicalContainerError: physical .g2mod ZIP container fields are not
#    consumed by the offline SDK: formatVersion, files
```

离线描述符使用：

```json
"artifact": { "sha256": "<64 lowercase hex>", "size": 22565481 }
```

而不是 ZIP 的 `files[]`/`payloads[]`。ZIP 解压、路径穿越、ZIP bomb、Pak 条目哈希与最终 Pak 构建不在本 SDK 内。

## 测试

```text
$ python -m pytest tests/platform/test_sdk.py -q
70 passed, 35 subtests passed

$ python -m unittest tests.platform.test_sdk -v
Ran 70 tests

OK
```

覆盖点：

- SemVer 优先级、build 忽略、非法版本、prerelease 前导零；
- `*`/AND/精确/严格比较器、非法语法、prerelease 范围；
- 稳定 ID、物理字段拒绝、未知字段、artifact 哈希、重复 JSON 键、BOM/UTF-8；
- required/optional 依赖、下游影响、版本不满足；
- 目标 gameId/gameVersion/engine/pak；
- 确定性拓扑、preferred order、loadAfter/loadBefore、依赖环与顺序环；
- A/B 显式 winner、loser 整 Mod 排除、loser 依赖忽略、保留者依赖 loser 阻断、winner 被另一组排除；
- 注册冲突（大小写折叠）与 provenance；
- Set/Add/Multiply/Replace 冲突、混合、去重、未解析、非有限结果；
- 锁内容、输入顺序无关指纹、artifact 变化、篡改检测；
- Schema 顶层字段与代码 `DESCRIPTOR_FIELDS` 一致，且不含物理字段。

## unreal-bridge 只读诊断证据（2026-11-20）

通过 MCP 只读调用 `puerts_diagnostic`：

- `success=true`；`transport=named_pipe`；`execution_context=puerts_node_v8_in_process`；
- `is_game_thread=true`；`actor_count_total=12`；`native_actor_query_ms≈0.0132`；
- `session.editor_pid=86660`；
- `project_path=D:/G2Depart_ModVersion/ModSDK/G2ModSDK`；
- `uproject_path=.../G2ModSDK.uproject`；
- 管道：`\\.\pipe\UE427PuerTSMCP_G2ModSDK_f7ce077b`。

`bridge_command_status` 返回 `status_error_code=status_record_absent`：编辑器启动时没有设置 `MCP_PUERTS_STATUS=1`，因此没有状态记录。该结果只说明没有命令在途记录，不表示编辑器离线；上面的 diagnostic 已证明编辑器与 PuerTS 通道在线。

本次实现**未调用**任何会修改 UE 资产、关卡、蓝图、项目设置或启动 PIE 的 MCP 工具。

## 明确不做（无虚假运行时支持）

- `.g2mod` ZIP/`g2mod.json`/`files`/`payloads` 解析；
- Pak 读取、校验、重打包、挂载；
- 游戏启动、PIE、热加载、运行期注入、UE4SS/Puerts 运行时；
- AssetRegistry 新资产发现、游戏内 Mod 菜单；
- 存档读取/改写/自动修复；
- 修改原版游戏、Pak、存档、现有 manager 代码或 UE 编辑器资产。

发布版运行时边界以 `docs/research-round1/国际版-运行时与存档证据.md` §12 为准：启动期 Pak 覆盖 + 外部文件管理可行；运行期注入/热加载/新增可枚举资产在当前证据下不可行。

## 设计约定

- 未知顶层字段、未知 `requiredFeatures`、物理容器字段一律拒绝。
- JSON 重复键、非法 UTF-8、BOM、超过 1,000,000 字节或 32 层嵌套一律拒绝。
- 所有输出在排序后生成；不使用时间戳、随机数、绝对路径、用户名或占位哈希。
- 描述符 SHA 与锁指纹仅由声明内容与解析结果决定。
