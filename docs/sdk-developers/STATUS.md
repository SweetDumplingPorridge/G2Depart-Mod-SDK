# STATUS — SDK 开发者文档交付状态

日期：2026-11-21
范围：`docs/sdk-developers/` + `examples/sdk_developers/simple_weapon/` + `tests/sdk_developer_docs/`

## 1. 交付文件

| 文件 | 状态 | 说明 |
| --- | --- | --- |
| [README.md](README.md) | 已写 | 三层模型、生命周期、当前事实快照、导航 |
| [01-quickstart.md](01-quickstart.md) | 已写 | 10 分钟描述符 Mod + dry-run |
| [02-mod-manifest-and-loading.md](02-mod-manifest-and-loading.md) | 已写 | 描述符字段、加载优先级、模块状态 |
| [03-weapons-and-attachments.md](03-weapons-and-attachments.md) | 已写 | 四个数据结构、操作词汇、clone-row 证明、UI 容量 |
| [04-gui-and-stats.md](04-gui-and-stats.md) | 已写 | GUI v2（proposed）、数值来源、研发/选择器容量 |
| [05-build-test-and-publish.md](05-build-test-and-publish.md) | 已写 | CLI 全参数、fail-closed、状态门禁、发布/回滚/许可 |
| [06-api-reference.md](06-api-reference.md) | 已写 | 平台/框架/扩展/政策/UI API 与错误码 |
| [07-troubleshooting.md](07-troubleshooting.md) | 已写 | 按层的错误码 → 原因 → 修复 |
| [08-migration-and-versioning.md](08-migration-and-versioning.md) | 已写 | 稳定性边界、锁/枚举/UI 迁移 |
| [09-sample-mod-walkthrough.md](09-sample-mod-walkthrough.md) | 已写 | 示例逐行讲解与诚实边界 |
| [STATUS.md](STATUS.md) | 本文件 | 验证与限制 |
| `examples/sdk_developers/simple_weapon/mod.py` | 已写 | registry-only demo，非可玩武器 |
| `examples/sdk_developers/simple_weapon/README.md` | 已写 | 运行方式与边界 |
| `tests/sdk_developer_docs/__init__.py` | 已写 | unittest 发现用 |
| `tests/sdk_developer_docs/test_docs.py` | 已写 | 文件齐全、相对链接、Python 代码块编译 |
| `tests/sdk_developer_docs/test_example_registry.py` | 已写 | 示例注册/加载/确定性证明 |
| `tests/sdk_developer_docs/test_api_and_clone.py` | 已写 | 最小 API、clone-row、STALE_SOURCE_SHA |

未修改 SDK、Mod、其他文档、原版资产、Pak 或存档；未部署、未启动游戏。

## 2. 测试与执行状态

编写了以下测试：

```text
tests/sdk_developer_docs/test_docs.py
tests/sdk_developer_docs/test_example_registry.py
tests/sdk_developer_docs/test_api_and_clone.py
```

计划执行命令：

```text
python -m pytest tests/sdk_developer_docs -q
```

**观察到的执行证据（2026-11-21 03:08，环境中的 pytest 9.0.2 / CPython 3.13）：**

| 证据 | 观察 |
| --- | --- |
| `tests/sdk_developer_docs/__pycache__/test_*.cpython-313-pytest-9.0.2.pyc` | 三个测试模块已被 pytest 导入 |
| `.pytest_cache/v/cache/nodeids` | 包含本目录全部 **18** 个测试（`test_api_and_clone` 9、`test_docs` 4、`test_example_registry` 5） |
| `.pytest_cache/v/cache/lastfailed` | **不包含**本目录任何测试 |
| `examples/sdk_developers/simple_weapon/__pycache__/mod.cpython-313.pyc`（03:08） | 示例模块被实际导入，说明示例注册测试执行过 |
| `lastfailed` 同时记录了 13 个**其它目录**的失败（`r7_heavy_dualammo`、`r72_ptrd_ptrs_attachment`、`r72_research_ui`、`r71_attach_research_widget`） | 这是全仓既有状态，不属于本任务改动 |

因此可以说的只有：

- 本目录 18 个测试**被收集并执行**，且最后一次 pytest 运行没有把它们记为失败；
- **不能**据此宣称整个仓库测试全绿（`lastfailed` 里仍有其它目录的失败）；
- 本次没有捕获 pytest 的 stdout/退出码，所以不写具体“N passed”计数。

手工重跑命令（本次会话中手动 Bash 被权限拦截，以下命令未由我直接执行）：

```text
cd D:\G2Depart_ModVersion
python -m pytest tests/sdk_developer_docs -q
```

手动尝试被拦截的记录：

```text
python -V
python -m pytest tests/sdk_developer_docs -q
pytest tests/sdk_developer_docs -q
python -B -m unittest discover -s tests/sdk_developer_docs -t . -v
```

这些命令返回权限提示（`Allow Bash to run ...?`），没有产生 stdout。上面的结论只来自 `.pytest_cache` 与 `__pycache__` 的磁盘证据，不来自我抓取的控制台输出。

请在允许执行 Python 的环境中运行上面的命令；如果失败，测试会给出具体文件/块/断言。

## 3. 已做的静态核对（非执行）

逐文件阅读并对照了：

| 事实 | 来源 |
| --- | --- |
| 描述符字段/约束/错误码 | `sdk/platform_sdk.py` |
| 模块加载优先级/状态判定 | `sdk/weapon_extension_sdk.py` `load_module` |
| 四个数据结构字段 | `frameworks/weapon_framework.py` |
| 操作词汇/合并/基线 SHA | `weapon_framework.WeaponRegistry` + `merge_asset_operations` |
| CLI 参数/输出根限制/退出码 | `scripts/r7_sdk_merge.py` `main`/`run` |
| UI 分配/容量/保留表 | `weapon_extension_sdk.plan_ui` / `RESERVED` |
| 研发策略/槽位/通道证据 | `scripts/r72_research_policy_sdk.py` |
| 4 格/104 项/卸载缺口 | `scripts/r72_research_ui_schema.py` + R7.2 报告 |
| 当前锁绑定（11/13/14） | `build/ReleaseProbe/R7/main/weapon-ids.lock.json` |
| GUI B7/B8 缺陷 | `docs/R72-Weapon-GUI-Parity-Contract.md` |
| R7 失败与 R7.1/R7.2 待验收 | `docs/R7-人工测试失败与R7.1验收门禁.md`、`docs/R72-AgentG-PolicySDK.md` |

## 4. 明确限制（与文档正文一致）

1. **没有运行时**：本 SDK 不注入、不热加载、不新增可枚举资产；文档没有暗示相反能力。
2. **R7 发布版失败**：更大重型手枪曾出现无枪线/无伤害与百万级弹药循环；失败 Pak 保留。
3. **R7.1/R7.2 待人工验收**：静态合并与 Cooked 回读不等于游戏通过。
4. **GUI v2 未定稿**：文档标注 `proposed / experimental`。
5. **编号漂移**：`mods/large_heavy_pistol/mod.py` 写 `NewEnumerator14`，冻结锁是 ordinal 11；文档把它作为“不要硬编码”的反例。
6. **PTRD 中央路径未运行**：其 `asset_operations()` 使用 r29 Pak 成员 SHA，被 `STALE_SOURCE_SHA` 阻断；正确基线是 `research/PTRD/json` 的 JSON SHA。
7. **PTRS 计划武器**：`PLANNED_UNBOUND`，初始 1 发，无独立资产。
8. **费用/公式/降噪**：未指定就写 `null`/`BLOCKED`，没有发明数值。
9. **许可证**：Ravenfield 第三方资产不得再分发；PTRD 模型 CC BY 4.0 需署名。

## 5. 环境阻塞记录

本次会话中，**手动**执行 Python/pytest 被权限拦截，因此我无法亲自抓取控制台 stdout 或退出码。但磁盘证据（`.pytest_cache`、`__pycache__`）显示环境在 03:08 运行过 pytest：本目录 18 个测试全部被收集，且不在 `lastfailed` 中。

复现：

```text
cd D:\G2Depart_ModVersion
python -m pytest tests/sdk_developer_docs -q
```

若该命令可用，会覆盖：

- 11 个文档文件是否存在；
- 所有相对链接是否可解析；
- 所有 `python` 代码块是否可 `compile()`；
- `build_extension_plan` 等最小 API 是否存在；
- 示例 Mod 是否按文档返回 `PARTIAL`；
- clone-row 是否保留 donor、只覆盖声明字段；
- 错误基线是否返回 `STALE_SOURCE_SHA`；
- 占位产物 SHA/物理字段/锁篡改是否被拒绝。

如果这次运行的 stdout 显示任何失败，请以 stdout 为准；`lastfailed` 只记录失败集合，不提供通过计数。
## 6. 主控独立复验（覆盖上述 Agent 的权限限制）

**2026-11-21 03:08（Windows 本地时间）**：主控通过已授权的远程 PowerShell **实际执行**了以下命令，拿到了 stdout 与退出码；因此上面“Agent 自身无法执行 pytest”的说明仅描述 Agent 自己的执行权限，不是项目最终的测试状态。

```text
cd D:\G2Depart_ModVersion
python -m pytest tests/sdk_developer_docs -q --disable-warnings
..................                                                       [100%]
18 passed in 0.23s
Process completed with exit code 0
```

还独立运行了：

- `python -m py_compile examples/sdk_developers/simple_weapon/mod.py`：退出码 0。
- `sdk.weapon_extension_sdk.load_module(examples/sdk_developers/simple_weapon/mod.py, OriginalAssets(research/PTRD/json))`：输出 `example PARTIAL sdk.demo.simple_weapon 1 1`，无加载错误；这是预期的 **registry-only** 演示而不是可玩武器。
- 单独创建一份位于 `build/ReleaseProbe/R7/agent_d/doc_probe_mod/` 的临时描述符实例，运行 `python scripts/r7_sdk_merge.py --mods ... --use-fixtures never --original research/PTRD/json --dry-run`：退出码 0，`statuses.OFFLINE_PLAN=pass`、`COOKED_STATIC_PASS=not-run`、`PUBLISHED_GAME_PASS=not-run`、`mergedAssets=[]`、`uiStatus=OFFLINE_PLAN`。临时实例可清理，独立示例保留。

**验收结论：本套文档/链接/可导入 API/示例代码的自动化检查为 18/18 PASS；游戏运行、GUI v2 和配件真实效果仍是另一个未完成的验收范围，不应混淆。**
