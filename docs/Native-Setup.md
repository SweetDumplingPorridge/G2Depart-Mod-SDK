# 在本机编译 UE4.27.2 工程

离线注册、打包和检查声明不需要启动编辑器。编译项目模块需要本机引擎和 C++ 工具链。使用 MCP 操作蓝图还需要项目内插件和客户端连接。SDK 不分发引擎、编译器或第三方二进制。

## 首次安装

在 Windows x64 上准备 Python 3.13、Git、Node.js 与 npm、PowerShell、UE4.27.2、Visual Studio 2019 C++ Build Tools v142 和 Windows 10 SDK。已验证的主机 Node.js 为 24。插件内部使用的 Node 16 库需单独准备。

关闭目标工程的编辑器。保留工程副本或版本控制快照，包括 .uproject、Config 和 Plugins。仅使用可信的桥接源码和依赖，安装会运行 npm、PowerShell 和本机编译代码。以下 PowerShell 示例从 SDK 根目录执行，路径按实际修改。

```powershell
$bridge = 'D:\Dev\UE4-MCP-Bridge'
git clone https://github.com/RBG-WebDesign/UE4-MCP-Bridge.git $bridge
git -C $bridge checkout --detach 52325fb1ff1372928c79ce804b70c5cd973e35a1
$source = 'D:\Dev\puerts'
git clone --depth 1 --branch Unreal_v1.0.9 https://github.com/Tencent/puerts.git $source
$node16 = 'D:\Dev\puerts_nodejs.tgz'
if (Test-Path -LiteralPath $node16) { throw '请使用空闲下载路径，已有缓存可跳过下载' }
curl.exe -fL --retry 3 https://github.com/Tencent/puerts/releases/download/Unreal_v1.0.9/puerts_nodejs.tgz -o $node16
$stage = @('--bridge-root', $bridge, '--puerts', "$source\unreal\Puerts", '--node16', $node16)
python -m sdk.stage_puerts @stage
python -m sdk.stage_puerts @stage --apply
```

每步成功后再执行下一步。准备工具核对 [PuerTS 发行包](https://github.com/Tencent/puerts/releases/tag/Unreal_v1.0.9) 的 SHA-256，仅读取[桥接项目要求的 Node 16 依赖](https://github.com/RBG-WebDesign/UE4-MCP-Bridge/blob/52325fb1ff1372928c79ce804b70c5cd973e35a1/docs/PUERTS.md)。也可将 --node16 指向包含头文件和 Win64 库的 nodejs_16 本地缓存目录。准备工具仅选取 Plugins/Puerts.lock.json 中的文件，切换 UseNodejs 并按哈希匹配换行。校验失败时核对报错文件和版本，勿重写锁。已有完整且通过锁校验的 Plugins/Puerts 可跳过准备步骤。

```powershell
$setup = @('--ue-root', 'D:\Epic\UE_4.27', '--bridge-root', $bridge, '--project', (Resolve-Path '.\ModSDK\G2ModSDK\G2ModSDK.uproject').Path)
python -m sdk.native_setup @setup --build-modules
python -m sdk.native_setup @setup --build-modules --apply
```

第一条 Python 命令预览计划。第二条严格校验插件依赖，按需运行 npm ci、构建 MCP 服务、安装项目插件、生成项目旁的 g2sdk.mcp.json，再调用 UBT 编译 Win64 Development Editor。保留桥接目录，配置会引用它。安装拒绝覆盖已有插件和不同的同名配置。中途失败可能留下部分输出，先检查工程差异。仅模块编译失败时，修复工具链后运行 `python -m sdk.native_setup @setup --modules-only --apply`。需要回退时关闭编辑器和服务，按安装前快照还原工程与客户端配置。

## 验证蓝图

1. 将 g2sdk.mcp.json 的 mcpServers 条目导入客户端，避免与其他工程的同名服务混用。重启客户端并打开目标 .uproject。
2. 运行 puerts_diagnostic，核对项目目录与 .uproject 所在目录一致。遇到 session_stale 时检查目标工程是否已打开、插件是否已加载、服务环境中的 MCP_UNREAL_PROJECT_ROOT 是否指向正确目录。项目不匹配时停止写入。
3. 编译并保存蓝图，检查编译错误、实际引脚、事件调用和退出条件。关闭重开后复查生成类。UBT 只编译本机模块。还需 Cook、融合、核对类引用并在隔离游戏里检查状态切换。

## 自有角色与装备检查

- 身体的每个变体都要检查骨架、蒙皮权重、材质槽和衣物覆盖。先在编辑器单独播放动作，再叠加头发、服饰、装备逐件排查。若单独播放已穿模，修正姿势、权重或几何。若仅游戏中出现，核对实际绑定类、原版残留组件以及挂点变换。
- 若相隔很远的多个部位同时变成肤色，先核对这些面是否共享同一个材质槽。玩家自有身体会在切换时清除原版身体材质覆盖。模型仍需自行制作和绑定材质，FBX 内的颜色不会自动生成发行版材质。
- 在实际装备切换时检查日志中的 `wrong Skeleton`。AnimBP 与身体使用同一个骨架仍不足以保证外部 Montage 兼容。需要为目标骨架制作或重定向动作，并检查游戏调用端实际使用的资源。
- 在活动网格或其 Skeleton 上确认名为 `Weapon` 的挂点或骨骼，使用预览物检查手部相对位置。骨架名称表出现该名称仍须核实父骨和变换。检查导入单位和轴向。为模型指定自己的材质并确认 Cook 后引用，避免引擎网格占位材质。
- `idleAnimation` 仅播放单段预览。完整动作使用 `animationClass` 指向同骨架 AnimBP 生成类，二者选一。检查移动、腾空、落地、姿态优先级、事件触发与复位、打断和重复触发。
- `portrait` 指向已 Cook 的自有 Texture2D。逐一检查选择页、配置页和战斗 HUD，切回原版角色验证回退。
- 武器静态展示网格用 `appearance.mesh`。组件局部位置 `meshLocation` 用厘米，`meshScale` 为三个正数，默认 [1,1,1]，`meshRotation` 按 Pitch、Yaw、Roll 填角度，默认 [0,0,0]。旧包若依赖模板的隐式缩放或旋转，需要显式填写。挂点 `mounts` 单独配置。
- 配件的 `displayMesh` 用于展示，`equippedMesh` 用于装配。研发列表只证明分类。应用后回场景，从无遮挡角度检查装备与角色的相对位置。
- 混合构建回执的 `visualWarnings` 标出缺失声明、单段预览、可疑材质导入和挂点名称缺失等线索。无法读取配套骨架时挂点标为 UNKNOWN。无警告也需要实机验收。

## 主武器选择菜单

在 1.0.54 中，原版主武器选择列表有 6 行，包含“不携带”。混合构建会同时处理武器箱和出发前的选择页。新增条目超过原版容量时，菜单保持原高度，鼠标移入列表后可用滚轮上下浏览。作者不需要声明控件或修改原版 UI。仅使用底层批处理函数时，通过 `scroll_donor` 传入原版 `UI_quest_day_main` 的解码结果。

## 编辑器保持连接时运行 Cook

如果打包日志出现 EADDRINUSE，检查是否有第二个编辑器实例占用了桥接管道。仅在当前编辑器已连接、Cook 子进程重复加载桥接模块时使用以下步骤。先保存工程，确认没有其他打包或插件更新任务。使用安装插件时同一份独立桥接源码，恢复前保持源码不变。

在 SDK 根目录执行，替换示例路径。省略 --apply 可预览。

```powershell
$project = 'D:\Projects\Example\Example.uproject'
$bridge = 'D:\Tools\bridge'
python -m sdk.cook_guard prepare --project $project --bridge-root $bridge --apply
```

准备成功后，通过已连接的 puerts_project_package_start 先预览再提交。使用 puerts_job_status 等待终态，并通过 puerts_job_result 和打包日志核对结果。准备期间项目插件描述符哈希会临时变化，MCPBridgeEditorPanel 和 MCPBridgePuerTS 不随命令行 Cook 加载。不要在此期间重新安装插件。

任务结束后，无论成功、失败或取消，都要执行恢复。连接中断时先确认打包进程已退出。

```powershell
python -m sdk.cook_guard restore --project $project --bridge-root $bridge --apply
```

恢复会逐字节核对原始描述符。遇到本地修改或版本不符时工具拒绝覆盖，请先核对源码版本与项目差异。最后用 puerts_diagnostic 核实工程路径。

### 原生工程的交付前检查

1. 用 `puerts_read_property` 读取骨骼网格的 `Materials`，逐槽核对 `materialSlotName` 和 `materialInterface`。后者为 `None` 表示该槽没有默认材质。独立创建材质后，还要在 Skeletal Mesh Editor 的 Materials 面板按槽名分配并保存，确认材质支持 Skeletal Mesh。静态网格另查 Static Materials。保存后重开资产复查，并核对 Cooked 引用及打包成员。
2. 若 `puerts_set_property` 返回 `Writable property is not approved.`，该次写入未获批准。使用编辑器原生面板完成分配。不要将计划、创建资产或导入 FBX 成功视为已分配材质。
3. 预览低姿态动作时固定地面高度，逐帧检查蒙皮顶点最低点和根骨轨迹。分开记录根骨旋转产生的下沉、胶囊高度变化与组件偏移，避免全局抬高网格影响站立。检查进入和退出过渡，尤其是非循环片段的尾帧。
4. 战斗 HUD 优先读取可选短名 `hudName`，未设置时使用 `displayName`。主名称控件显示所选字段，副名称控件留空。肖像单独通过 `portrait` 声明。长名称需要在目标分辨率检查裁切。

### 骨骼网格导入尺寸

先用项目的工具列表确认是否有 `puerts_asset_import`。只有 `puerts_texture_import` 时无法用它导入 FBX。下列离线命令接受骨骼网格导入返回的 data、完整响应或单个文本块的 MCP Inspector JSON。

```powershell
python -m sdk.author_cli check-import mesh-result.json --height-cm 175 --tolerance 0.15
```

将高度替换为模型在绑定姿势下预期的包围盒高度，包含头饰等突出部位。默认允许相对偏差 15%。检查依据是 `mesh_bounds.size[2]`，单位厘米。匹配返回 0，尺寸异常或输入不合法返回 2。`scaleRatio` 是预期高度与读回高度之比。若相差约 100 倍，先检查场景单位和导出缩放，在源文件副本中对网格、骨架与全部动作采用相同转换。重新导入到新路径，核对身高、根骨位移、时长和实际骨架引用。预检不会修改资产，也不能证明画面正确。

## 检查循环动作的首尾方向

先在源工具里逐帧求出两个关节的世界坐标。始终按同一顺序相减，例如左肩减右肩，保留三维向量。按播放顺序将包含首尾帧的向量写入 UTF-8 文件 directions.json。每个样本都应有非零长度。

```json
{"samples":[[1,0,0],[0.98,0.2,0],[1,0,0]]}
```

```powershell
python -m sdk.author_cli check-loop directions.json --max-gap-degrees 10
```

默认允许 10°。首尾三维夹角 `gapDegrees` 在阈值内返回 0，超限或输入无效返回 2。`maxStepDegrees` 是相邻帧最大夹角，`maxExcursionDegrees` 是相对首帧的最大夹角。后两项仅供排查。完整转身也可能首尾一致。

分别检查肩、手、脚。若只有上身首尾差异很大，先确认该片段是否用于按方向取样，再核对导出范围。非循环动作无需满足此检查。继续检查根骨位移、脚滑、布料和游戏内过渡，单组方向不能证明循环自然。

## 核对骨骼网格材质

保存网格并重新打开工程。使用 `puerts_read_property` 读取该网格对象的 `Materials`，将单次返回的 MCP JSON 或解包后的 data 对象保存到 slots.json。先核对 target.path 是预期资产。仅有 FBX 导入回执里的槽名无法证明材质已绑定。

```powershell
python -m sdk.author_cli check-materials slots.json
```

`unbound` 列出从 0 开始的空槽和引擎默认材质索引，存在此类槽位或输入无效时返回 2。`duplicateNames` 提示按名称绑定时可能有歧义。空槽请在骨骼网格编辑器 Asset Details → Materials 选择已创建的材质，保留槽名、顺序及 LOD 映射。保存并重开后重新读回，逐项对照预期路径。若返回 0 但游戏显示异常，继续查材质是否支持骨骼网格、Cook 依赖和组件材质覆盖。检查仅判断读回引用，不加载资源或验证最终渲染。

### 导入时按槽名绑定

编译 SDK 的 Editor Target 后重新启动 UE4.27 编辑器。先在工程中创建并保存适用于骨骼网格的材质。为目标网格的**导入包路径**准备 UTF-8 JSON。去掉开头的 `/Game/`，在工程的 `SourceAssets/MaterialBindings/` 下保留其余目录和包名，扩展名为 `.json`。若导入后再移动网格，仍使用移动前的包路径。

例如导入包 `/Game/Characters/Scout/SK_Scout` 对应 `SourceAssets/MaterialBindings/Characters/Scout/SK_Scout.json`。

```json
{
  "Cloth": "/Game/Characters/Scout/M_Cloth.M_Cloth",
  "Metal": "/Game/Characters/Scout/M_Metal.M_Metal"
}
```

键是网格的 MaterialSlotName，值是工程内已存在材质或材质实例的对象路径。键必须唯一，避免仅大小写不同的名称。未列出的槽保留原引用。导入时映射为空、引用无法加载、槽名不存在或网格槽名重复，会放弃整组绑定。导入本身仍可能成功，检查输出日志中的 `G2ModSDK material bindings rejected` 并读回每个槽。

没有配置文件时沿用原导入行为。该功能不会自动创建材质、导入贴图或修改已经导入的网格。修改映射文件不会立即生效。先在新路径试导入，明确保存网格，重开工程后用上面的检查确认绑定。

首次将材质用于骨骼网格时，UE 可能自动设置 `bUsedWithSkeletalMesh`。检查材质的 Usage 和输出日志，同时保存受影响的材质和网格，避免 Cook 缺少相应着色器。重新启动后，`puerts_find_assets` 能列出尚未加载的资产。如果 `puerts_read_property` 返回 `Object not found`，先核对工程和对象路径，再调用 `puerts_cloth_inspect`，将网格包路径传给 `skeletal_mesh` 以加载网格，然后重新读取 Materials。逐槽比对材质路径、顺序和导入槽名。

### 匹配目标游戏的骨骼网格着色器

SDK 工程启用了 Support Compute Skin Cache。迁移旧工程时检查 `Config/DefaultEngine.ini` 中的下列设置，保留同一节下的其他配置。

```ini
[/Script/Engine.RendererSettings]
r.SkinCache.CompileShaders=True
```

重启编辑器并重新 Cook 受影响的材质。若网格的材质引用正确而游戏显示灰格，检查运行日志是否有 `Incomplete material` 和 `FGPUSkinPassthroughVertexFactory`。这类警告表示游戏需要的着色器变体不完整。仅重打包旧 Cooked 文件无法补齐。此项与 Groom 毛发渲染和布料模拟资产的创建分开验证。
