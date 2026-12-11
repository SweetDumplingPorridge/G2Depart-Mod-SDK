# UE4.27.2 Blueprint 作者工程

示例为 G2Depart 1.0.52 提供两个可编辑的自建 ActorComponent。用原版 UE4.27.2 打开 `G2RuntimeAuthor.uproject` 即可查看源蓝图。工程没有 C++ 模块，两个蓝图直接继承引擎的 ActorComponent。可以手动修改蓝图和导入素材。

| 蓝图 | 示例行为 |
| --- | --- |
| `BP_G2SDK_FireProbe` | BeginPlay 输出 `G2SDK_FIRE_PROBE READY`。两个无参自定义事件 `G2SDK_OnFirePressed` 与 `G2SDK_OnFireReleased` 分别输出 `PRESSED` 与 `RELEASED` |
| `BP_G2SDK_WorldStateProbe` | Blueprint Integer 属性 `SavedCounter` 初始值为 −1。宿主回填后，按 F7 在日志显示旧值并将值加一。既有世界缺少此字段时应读到声明默认值 100 |

两份原始示例资产是为 SDK 制作的诊断蓝图。首次组合的工程 Cook 和游戏内联合验收须分别执行。开火边沿表示输入回调，原版结算与扣弹按各自接口验收。世界状态测试在 F7 后用原版能力加点等会实际写入活动动态档的操作触发保存。[运行时 ABI](../../docs/SDK-Runtime-v1.md)

## 在 SDK 解包目录构建

准备安装的 UE4.27.2、Windows 上可用的 Python 3、repak 0.2.3、UAssetGUI 1.1.0 及本机 G2Depart 1.0.52 原版 Pak。以下变量为本机安装路径和未使用的构建目录。

```powershell
$ue = 'C:\Program Files\Epic Games\UE_4.27'
$repak = 'C:\tools\repak.exe'
$uassetgui = 'C:\tools\UAssetGUI.exe'
$stock = 'C:\Games\G2Depart\G2_depart\Content\Paks\G2_depart-WindowsNoEditor.pak'
$output = 'C:\G2Author\RuntimeExample'

powershell.exe -NoProfile -File .\examples\runtime-author\Build-Sample.ps1 `
    -UeRoot $ue -Repak $repak -Output $output
python -B -m sdk.author_cli build-mixed "$output/runtime-author.g2mod" `
    --stock-pak $stock --repak $repak --uassetgui $uassetgui --output "$output/fusion"
```

示例脚本用 `CompileAllBlueprints` 按声明中的类路径限定编译范围，再用 `Cook` 生成这两个组件的运行时资源。输出保留两份原生日志、Cooked 文件和 Pak 暂存成员。repak 使用 V11 和 `../../../` 挂载点，作者包由公开 CLI 验证。融合回执应记录两个组件和一个世界状态绑定，产出单一候选 Pak。用隔离游戏挂载验证，保留正式游戏和存档。

## 修改为自己的 Mod

在 SDK 解包目录运行 `python -B -m sdk.author_cli init <新目录> --id author.example --name Example` 获取 `assets.unrealRoot` 和 `assets.pakRoot`。创建自己的 Blueprint 工程，或复制示例工程及其两个蓝图。在 UE Content Browser 内移动资产到自己的 `unrealRoot`，并同步修改声明的 Mod ID、内容 ID、类路径与原始 Cook 包名。直接在文件系统改名可能留下旧资产引用。

### 用 UE4.27 MCP 创建源蓝图

可选的 UE4.27 MCP Bridge 是单独安装的编辑器工具。将桥接指向自己的 UE4.27.2 工程，确认 `puerts_diagnostic` 返回的是该工程且 `is_game_thread` 为真。SDK 的编译、Cook 和融合命令同样接受使用 UE 蓝图编辑器制作的源资产。

#### 在干净工程中准备公开依赖

需要 Node.js 与可构建 UE4.27 Win64 编辑器插件的 Visual Studio C++ 工具链。桥接源码使用 `52325fb1ff1372928c79ce804b70c5cd973e35a1`，PuerTS 使用腾讯的 `Unreal_v1.0.9`。提前下载的 Node.js 后端归档可在后续工程间复用。[UE4.27 MCP Bridge](https://github.com/RBG-WebDesign/UE4-MCP-Bridge) · [PuerTS 公开版本](https://github.com/Tencent/puerts/releases/tag/Unreal_v1.0.9)

先将 SDK 解压到较短的路径，例如 `D:\G2Author\SDK`。UE4.27 的 Win64 链接器会在生成较深的插件中间文件时遇到路径长度限制。以下命令在 SDK 解包目录执行，将工具源码和依赖放在 SDK 旁的 `deps` 目录。

```powershell
$sdk = (Get-Location).Path
$deps = Join-Path (Split-Path -Parent $sdk) 'deps'
New-Item -ItemType Directory -Path $deps -Force | Out-Null
$bridge = Join-Path $deps 'bridge'
$puerts = Join-Path $deps 'puerts-source'
$nodeArchive = Join-Path $deps 'puerts_nodejs.tgz'
$project = Join-Path $sdk 'examples/runtime-author/G2RuntimeAuthor.uproject'
$env:UE_ENGINE_ROOT = 'C:/Program Files/Epic Games/UE_4.27'

git clone --depth 1 https://github.com/RBG-WebDesign/UE4-MCP-Bridge.git $bridge
git -C $bridge fetch --depth 1 origin 52325fb1ff1372928c79ce804b70c5cd973e35a1
git -C $bridge checkout --detach 52325fb1ff1372928c79ce804b70c5cd973e35a1
git clone --depth 1 --branch Unreal_v1.0.9 --filter=blob:none --sparse https://github.com/Tencent/puerts.git $puerts
git -C $puerts sparse-checkout set unreal/Puerts
curl.exe -fL -o $nodeArchive https://github.com/Tencent/puerts/releases/download/Unreal_v1.0.9/puerts_nodejs.tgz
python -B ./examples/runtime-author/Prepare-Puerts.py --bridge-root $bridge --puerts-source $puerts --node-archive $nodeArchive
if ($LASTEXITCODE -ne 0) { throw 'PuerTS preparation failed' }

Push-Location $bridge
node Scripts/check-puerts-pin.mjs --strict
npm.cmd ci
npm.cmd run build
powershell.exe -NoProfile -File .\Scripts\install-mcp-bridge.ps1 $project -SkipBuild
& "$env:UE_ENGINE_ROOT/Engine/Build/BatchFiles/Build.bat" UE4Editor Win64 Development "-Project=$project" -WaitMutex -NoHotReload
if ($LASTEXITCODE -ne 0) { throw 'UE4Editor plugin build failed' }
npm.cmd run install:sync -- --project (Split-Path -Parent $project) --no-build
npm.cmd run install:check -- --project (Split-Path -Parent $project)
Pop-Location
```

还原工具按桥接的 `Puerts.lock.json` 选择文件，核对后端归档及每个输出文件的 SHA-256。纯蓝图工程使用引擎的 `UE4Editor` 目标编译插件。编译完成后，上游同步命令以工程目录为参数，记录当前 DLL 并核对安装。

安装器只配置目标工程，客户端应使用该工程的配置。使用 UE4.27.2 打开作者工程。编辑器启动后，可在桥接目录设置 `$env:MCP_UNREAL_PROJECT_ROOT = Split-Path -Parent $project` 并运行 `npm.cmd run smoke:editor`，确认客户端连接对应作者工程。

#### 创建和检查作者蓝图

1. 在 `/Game/MCPGenerated/` 下用 `puerts_blueprint_build` 创建 `ActorComponent` 及事件图。变量声明可用 `"type": "int"`。自定义事件的参数和 `puerts_blueprint_member_patch` 的函数参数使用完整类型对象，例如 `{"name":"CurrentStage","type":{"category":"int"}}`。布尔返回引脚应为 `{"name":"ReturnValue","type":{"category":"bool"}}`。
2. 用 `puerts_blueprint_graph_patch` 连接函数图。用 `puerts_graph_inspect` 核对函数签名、事件参数和引脚连接。仅有编译成功时，还要检查事件参数是否确实生成。
3. 用 `puerts_asset_move` 将完成的资产移动到 `validate` 返回的作者命名空间，再从目标路径读回并同步 `g2mod.source.json`。先完成图编辑再移动，因为桥接的蓝图写入限定在 `/Game/MCPGenerated/` 下。
4. 执行 `Build-Sample.ps1` 和公开 `build-mixed`。带素材与配套 Actor 时，用 `-CookOwnedAssets` 或 `-ImportSettings` 将它们随作者组件一起打包。

### 导入并打包资源

在 Content Browser 的作者目录导入 FBX、纹理、动画、WAV 等资产并保存。也可将原始资源交给 UE4.27 的 `ImportAssets` 命令。把以下示例中的作者路径替换为 `validate` 输出的 `assets.unrealRoot`。相对文件名以设置文件所在目录为准。

```json
{
  "ImportGroups": [{
    "GroupName": "Art and audio",
    "DestinationPath": "/Game/G2SDK/m_mnwgkylofzrgk5db/Art",
    "Filenames": ["Decal.png", "Signal.wav"]
  }]
}
```

```powershell
./examples/runtime-author/Build-Sample.ps1 -UeRoot $ue -Repak $repak -Output $output -ImportSettings './art/ImportSettings.json'
```

`-ImportSettings` 自动导入并 Cook 整个作者命名空间。导入不会覆盖已存在的源资源。已在编辑器导入和保存的项目可用 `-CookOwnedAssets`。脚本将作者目录中的 Cooked 资源、关卡和伴随文件放入同一个自有 Pak，然后调用 `package --pak` 生成 `.g2mod`。两种选项都省略时，只编译和 Cook 清单里的运行时组件。示例的 `clean.beta` 与同 ID 包不能同时启用。

当一个 FBX 同时包含骨骼网格和一个动作时，可以在同一 `ImportGroups` 数组追加下面的组。UE 创建网格、Skeleton 和 AnimSequence，三者随作者资源一起 Cook。打开网格和动画确认骨架和尺度后，在自己的角色或组件中引用这些资产。

```json
{
  "GroupName": "Skeletal mesh with one animation",
  "DestinationPath": "/Game/G2SDK/m_mnwgkylofzrgk5db/Rig",
  "FactoryName": "FbxFactory",
  "Filenames": ["Character.fbx"],
  "ImportSettings": {
    "bImportMesh": true,
    "bImportAsSkeletal": true,
    "bImportAnimations": true,
    "bImportMaterials": false,
    "bImportTextures": false,
    "MeshTypeToImport": "FBXIT_SkeletalMesh"
  }
}
```

纯素材包可从示例清除 `registrations` 和 `extensions.g2runtime`，为项目选择自己的 Mod ID，并把导入目标改到新 ID 的命名空间。此时脚本直接导入、Cook 和打包。导入异常见输出目录的 `import.log`，可调整输入后选择新的输出目录重试。同一个源工程只包含需要随此包交付的作者资产。
