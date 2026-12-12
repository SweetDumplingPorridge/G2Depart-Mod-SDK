# G2Depart Mod SDK

G2Depart 的第三方 Mod 开发工具包。提供内容注册、依赖与冲突解析、稳定内容 ID、作者打包、混合融合和 Mod Profile 管理。作者可实现自定义运行时行为，并通过公开接口调用原版结算。

当前混合构建目标为 G2Depart **1.0.54**、Unreal Engine **4.27.2** 和 Pak V11。1.0.52 可用于历史回归。L5 独立作者整体验收仍在开发中。 [版本与构建说明](docs/SDK-Target-1.0.54.md)

## 快速开始

制作原生蓝图或自有外观时，请先看[本机编译、MCP 安装与外观检查](docs/Native-Setup.md)。

在克隆目录用 Python 3.13 运行以下命令。离线声明校验和打包仅使用 Python 标准库。

```powershell
python -B -m sdk.author_cli --help
# 可选，离线检查原生动画蓝图构建请求
# python -B -m sdk.author_cli check-animation .\animation.json --strict
New-Item -ItemType Directory -Path .\scratch -Force | Out-Null
python -B -m sdk.author_cli init .\scratch\ExampleMod --id author.example --name "Example Mod"
python -B -m sdk.author_cli validate .\scratch\ExampleMod
python -B -m sdk.author_cli package .\examples\mixed-1.0.54\alpha --declarations-only --output .\scratch\alpha.g2mod
python -B -m sdk.author_cli package .\examples\mixed-1.0.54\beta --declarations-only --output .\scratch\beta.g2mod
```

实际融合需要自行准备主 Pak、官方补丁 Pak、UE4.27.2 的 UnrealPak、repak 0.2.3 与 UAssetGUI 1.1.0。自检默认检查 1.0.54 环境。构建输出应为新路径，原版解码缓存可复用。

```powershell
python -B -m sdk.author_cli doctor --game-root "$gameRoot" --ue-root "$ueRoot" --repak "$repak" --uassetgui "$uassetgui"
python -B -m sdk.author_cli build-mixed .\scratch\alpha.g2mod .\scratch\beta.g2mod `
    --stock-pak "$stockPak" --official-patch-pak "$officialPatch" --unrealpak "$unrealPak" `
    --repak "$repak" --uassetgui "$uassetgui" --stock-cache .\scratch\stock-cache `
    --output "$PWD/scratch/fusion"
```

## 文档

- [内容注册与稳定 ID](docs/SDK-Content-Registry.md)
- [角色](docs/SDK-Standard-Character.md) · [装备与配件](docs/SDK-Equipment.md) · [天赋](docs/SDK-Talent-Trees.md) · [日常任务](docs/SDK-Daily-Quests.md)
- [运行时公开接口](docs/SDK-Runtime-v1.md) · [可编辑蓝图示例](examples/runtime-author/README.md)
- [Mod 容器格式](docs/SDK-G2mod-Container.md) · [SDK 源码索引](sdk/README.md)
- [1.0.54 混合声明示例](examples/mixed-1.0.54/README.md)

主要源码在 `sdk/`、`manager/`、`frameworks/` 和 `scripts/`，作者示例在 `examples/`，编辑器宿主工程源码在 `ModSDK/`。示例蓝图使用 SDK 自制源资产。

## 开发与分发

本仓库面向源代码与作者示例。游戏安装、原版 Pak、官方补丁、存档、融合输出及外部工具依赖均需在本机单独准备。使用隔离游戏与隔离存档测试融合结果。

按 [贡献指南](CONTRIBUTING.md) 执行干净检出的离线测试。仓库目前没有授予开源或二次分发许可。G2Depart、Unreal Engine 和第三方工具的权利归各自权利人。
