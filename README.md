# G2Depart Mod SDK

G2Depart 的第三方 Mod 开发工具包。提供内容注册、依赖与冲突解析、稳定内容 ID、作者打包、混合融合和 Mod Profile 管理。作者可实现自定义运行时行为，并通过公开接口调用原版结算。

当前为开发预览。构建迁移目标为 G2Depart **1.0.54**、Unreal Engine **4.27.2** 和 Pak V11。环境自检已识别官方 1.0.54 补丁。当前融合编译器仍使用已验证的未打补丁 **1.0.52**，1.0.54 的 Cooked 适配和 L5 实机验收仍待完成。 [基线迁移状态](docs/SDK-Target-1.0.54.md)

## 快速开始

在克隆目录用 Python 3.13 运行以下命令。离线声明校验和打包仅使用 Python 标准库。

```powershell
python -B -m sdk.author_cli --help
New-Item -ItemType Directory -Path .\scratch -Force | Out-Null
python -B -m sdk.author_cli init .\scratch\ExampleMod --id author.example --name "Example Mod"
python -B -m sdk.author_cli validate .\scratch\ExampleMod
python -B -m sdk.author_cli package .\examples\daily-quests\alpha --declarations-only --output .\scratch\alpha.g2mod
```

实际融合需要自行准备本机游戏、repak 0.2.3 与 UAssetGUI 1.1.0。制作或编译蓝图还需要 UE4.27.2。自检默认检查完整的 1.0.54 环境。下面的历史融合用例需要单独的未打补丁 1.0.52 Pak，输出目录应为新路径。

```powershell
python -B -m sdk.author_cli doctor --game-root "$gameRoot" --ue-root "$ueRoot" --repak "$repak" --uassetgui "$uassetgui"
python -B -m sdk.author_cli build-mixed .\scratch\alpha.g2mod --stock-pak "$legacyStockPak" --repak "$repak" --uassetgui "$uassetgui" --output .\scratch\fusion
```

## 文档

- [内容注册与稳定 ID](docs/SDK-Content-Registry.md)
- [角色](docs/SDK-Standard-Character.md) · [装备与配件](docs/SDK-Equipment.md) · [天赋](docs/SDK-Talent-Trees.md) · [日常任务](docs/SDK-Daily-Quests.md)
- [运行时公开接口](docs/SDK-Runtime-v1.md) · [可编辑蓝图示例](examples/runtime-author/README.md)
- [Mod 容器格式](docs/SDK-G2mod-Container.md) · [SDK 源码索引](sdk/README.md)

主要源码在 `sdk/`、`manager/`、`frameworks/` 和 `scripts/`，作者示例在 `examples/`，编辑器宿主工程源码在 `ModSDK/`。示例蓝图使用 SDK 自制源资产。

## 开发与分发

本仓库面向源代码与作者示例。游戏安装、原版 Pak、官方补丁、存档、融合输出及外部工具依赖均需在本机单独准备。使用隔离游戏与隔离存档测试融合结果。

按 [贡献指南](CONTRIBUTING.md) 执行干净检出的离线测试。仓库目前没有授予开源或二次分发许可。G2Depart、Unreal Engine 和第三方工具的权利归各自权利人。
