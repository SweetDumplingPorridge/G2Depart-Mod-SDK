# 枪械与配件声明构建

用 `weapon` 和 `attachment` 向 SDK 注册基于原版样板的装备。当前构建针对 G2Depart 1.0.52、UE4.27.2 和 V11 Pak。作者只需提供声明，构建时从本地原版 Pak 读取数据和引用。

## 示例

| 作者包 | 声明 | 跨包关系 |
| --- | --- | --- |
| [Alpha](../examples/equipment/alpha/g2mod.source.json) | 野战卡宾枪、野战重型枪和野战配件组 | 野战配件组挂到 Alpha 的野战卡宾枪 |
| [Beta](../examples/equipment/beta/g2mod.source.json) | 预备卡宾枪和训练配件组 | 训练配件组使用 Alpha 的枪械 ContentID，并在清单声明对 Alpha 的 required 依赖 |

从解压后的 SDK 根目录运行。下面使用 PowerShell，新建的输出目录需位于已存在的父目录中。

```powershell
$equipmentOutput = Join-Path (Get-Location).Path 'equipment-output'
New-Item -ItemType Directory -Path $equipmentOutput
$alpha = Join-Path $equipmentOutput 'alpha.g2mod'
$beta = Join-Path $equipmentOutput 'beta.g2mod'

python -B -m sdk.author_cli package examples/equipment/alpha --declarations-only --output $alpha
python -B -m sdk.author_cli package examples/equipment/beta --declarations-only --output $beta
python -B -m sdk.author_cli build-equipment $alpha $beta --stock-pak '<原版 Pak 的绝对路径>' --repak '<repak.exe 的绝对路径>' --uassetgui '<UAssetGUI.exe 的绝对路径>' --output (Join-Path $equipmentOutput 'candidate-v1')
python -B -m sdk.author_cli build-mixed $alpha $beta --stock-pak '<原版 Pak 的绝对路径>' --repak '<repak.exe 的绝对路径>' --uassetgui '<UAssetGUI.exe 的绝对路径>' --output (Join-Path $equipmentOutput 'fusion-v1')
```

构建结果记录每件装备的 ContentID、冻结编号、源成员和输出哈希。继续为同一存档或配置构建时，用 `--previous-lock` 指向前一次构建的 `content-lock.json`，以保留已有编号。Beta 包单独构建时会因缺少 Alpha 被拒绝。

跨 Mod 配件必须声明对目标装备所属 Mod 的 `required` 依赖，并按 Mod ID 和版本范围匹配，如 `>=0.1.0 <0.2.0`。同一个启用配置内一个 Mod ID 只能选一个版本。依赖缺失、版本不符或重复 ID 会阻断构建，CLI 的错误数据会列出前置 ID、版本约束及实际版本（如果找到）。即使两个包同时传入，跨 Mod 配件缺少明确的 `required` 声明也会拒绝。

## 声明字段

每个条目使用 `modId:kind/name` 作为 ContentID，`kind` 应与 ID 内的类型相同。显示名称可以更改，已登记的 ContentID 要继续保留。

| 类型 | 字段 | 用途 |
| --- | --- | --- |
| `weapon` | `displayCN`、`displayEN` | 中文与英文名称 |
| `weapon` | `donorGunDataRow`、`donorGunSelectRow`、`donorHandRow`、`donorScaleRow` | 对应同一种原版枪型的样板行。示例组为 `1/7/2/2` 或 `2/8/3/3` |
| `weapon` | `baseStats` | 可选。只填写需要覆盖的基础数值，缺省字段继承原版样板。 |
| `attachment` | `weaponId` | 已启用的 SDK 枪械 ContentID |
| `attachment` | `donorAttachRow` | 原版无脚本配件样板行，由此继承槽位。样板配件的枪型必须与目标枪械的样板匹配 |
| `attachment` | `displayName`、`description`、`researchPoints` | 显示名称、说明及声明的研发点数，点数须为有限非负数 |
| `attachment` | `displayMesh` | 可选。包内作者命名空间的原生 `StaticMesh` 对象路径，形如 `/Game/G2SDK/<作者目录>/Props/Lens.Lens`。 |

声明 `displayMesh` 时，把该网格和依赖资源 Cook 到作者命名空间，通过 `package --pak` 封装，并用 `build-mixed` 融合。融合器核对资源归属和 Cooked 类型，在 `Table_attach_backpack_data` 中以新配件编号登记该资源，保留所选原版样板的显示变换。原版运行时配件 Actor 由 `donorAttachRow` 继承，Actor 内部组件使用该 Actor 自己的模型。声明图标、主武器外观和独立动作使用各自的接入路径。

`baseStats` 自 0.2.71 起支持 `damage`、`shotIntervalSeconds`、`spread`、`recoilUp`、`recoilLeft`、`recoilRight`、`range`、`reloadSeconds`、`emptyReloadSeconds` 和 `magazineCapacity`。时间使用秒，射程和散布使用与原版枪表一致的单位。伤害和散布可以为零。三项后坐值使用原版有符号字段。时间、射程须大于零，弹匣容量须为正整数并能存入 int32。

### 在 1.0.54 使用武器资源与命名配件槽

武器 `detail.appearance` 可以引用包内作者网格。融合器为该武器克隆原版样板 Actor，将武器数据行独立指向生成类。

```json
{
  "mesh": "/Game/G2SDK/<命名空间>/Models/Carbine.Carbine",
  "meshType": "StaticMesh",
  "meshLocation": [0, 0, 0],
  "mounts": { "muzzle": [32, 0, 8], "scope": [4, 0, 12] }
}
```

`meshType` 支持 `StaticMesh`（默认）和 `SkeletalMesh`。前者使用样板内唯一的空静态网格组件，后者使用枪械握持骨架。样板若有多个空组件，可用 `meshComponent` 指定其组件名，省略 `_GEN_VARIABLE`。坐标是原版组件父空间的厘米值。挂点名为 `muzzle`、`muzzleFlash`、`shotOrigin`、`ejection`、`aim`、`laser`、`grip`、`knife`、`stock`、`magazine`、`scope`、`tripod`，要求所选样板有该原版组件。生成类、网格路径和挂点坐标在 `bindings.equipment.presentation` 可查。

配件可填写 `detail.slot`，支持 `laser`、`grip`、`knife`、`stock`、`magazine`、`scope`、`muzzle`、`tripod`。融合器在父武器的样板枪型下选择同槽位的原版无脚本配件，或验证作者同时指定的 `donorAttachRow`。只填写旧的 `donorAttachRow` 仍按原版槽位。若样板没有该槽的配件，构建会指出缺失的对应关系。

1.0.54 的突击步枪样板行依次为 `donorGunDataRow: 5`、`donorGunSelectRow: 4`、`donorHandRow: 1`、`donorScaleRow: 1`。该样板提供激光、握把、枪托、弹匣、瞄具和枪口配件。轻型手枪样板依次是 `1/7/2/2`。要使用自有网格，需通过 `package --pak` 和 `build-mixed` 交付。

配件在装枪后使用的网格通过可选的 `equippedMesh` 声明。值是本 Mod 包内自有的 StaticMesh 对象路径，可以同时用于 `displayMesh`。SDK 为该配件生成独立的样板 Actor 并改写配件行的装配类引用。样板中有多个静态网格组件且 SDK 无法唯一选择时，填写 `equippedMeshComponent`，使用组件名并省略 `_GEN_VARIABLE`。装配 Actor 保留样板的组件变换、动画和其他逻辑。构建回执的 `bindings.equipment.equippedAttachments` 记录实际类和网格。

例如，`"baseStats": {"damage": 320, "shotIntervalSeconds": 0.12, "reloadSeconds": 3.8, "emptyReloadSeconds": 4.5}` 会为这把新枪覆盖四个原版字段。空仓换弹按弹匣剩余 0 发时的原版路径读取，配件与角色修正继续经过原有计算。实际射击间隔、换弹可结束的时刻与实扣伤害要在同一靶位和条件下测量。

## 当前构建范围

数据构建合并作者声明，生成装备枚举、数据表、选枪界面和已核对的玩家与队友挂点分派。示例用原版模型和动作引用，可用于检查多作者新增的武器、配件是否都保留在数据候选中。

`build-mixed` 从固定版本原版 Pak 构建可隔离安装的候选，并与角色、天赋、日常和自有 Cooked 包使用同一内容锁。第三方装备研发及扣费已有分项实测。每把武器的实际使用、换弹、队友和重载需要以作者包实测确认。自有资源走 `package --pak`，模型、动画与各内容的绑定能力以对应声明和运行时接口为准。[自有资源](SDK-Runtime-v1.md)

## 管理器挂载与依赖

管理器可在 1.0.52 隔离运行目录挂载一份融合 Pak。安装会重新读取参与构建的每个 `.g2mod`，检查 Mod ID、版本约束及解析顺序，并核对归档和融合 Pak 的 SHA-256。缺少 required 前置、版本不满足、重复 ID 或包与构建回执不一致会使安装失败。已挂载候选会在启动前再次经过同一检查，安装事务中断后可用回滚入口恢复。

隔离交付包含 `Install-Isolated.cmd`、`Verify-Isolated.cmd`、`Launch-Isolated.cmd` 和 `Rollback-Isolated.cmd`。安装、复查和回滚同时提供管理器 CLI 入口。计划预检可在没有游戏目录时运行。

```powershell
python -B -m manager.g2mod_manager.cli check-profile $alpha $beta
python -B -m manager.g2mod_manager.cli activate-isolated $alpha $beta --receipt $activationReceipt --isolated-root $isolatedRoot
python -B -m manager.g2mod_manager.cli verify-isolated-activation $alpha $beta --receipt $activationReceipt --isolated-root $isolatedRoot
python -B -m manager.g2mod_manager.cli rollback-isolated --isolated-root $isolatedRoot
```

`$alpha` 和 `$beta` 代表回执所列的所有作者包。实际候选应提供完整包集合。上面的 `build-equipment` 数据产物仅用于检查声明构建，管理器拒绝为其生成可挂载回执。

原版构建回执位于 `fusion-v1/receipt.json`。工作区使用 `scripts/stage_managed_sdk_candidate.py` 准备托管隔离。历史 `build-equipment-runtime` 入口依赖固定宿主回执和已验收的继承包，供旧候选复现。新作者从上面的 `build-mixed` 命令开始。

## 展示和装配共享材质

当组件预览与默认网格的材质不一致时，使用 [自有网格默认材质](SDK-Standard-Character.md#为自有网格指定融合后默认材质) 中的 `detail.meshMaterials`。武器用 `appearance.mesh` 的路径。配件若使用不同的展示和装配网格，在同一个映射中分别指定两份网格的槽。示例中的槽名需替换为各自网格的实际名称。

### 配件的局部变换

原版配件 Actor 可能在网格组件上保存了样板专用的位移、旋转或缩放。只有在已声明 `equippedMesh` 时，才可在同一 `detail` 中添加 `equippedTransform`。下例将该组件的局部变换重置为单位变换，适用于已按父组件原点制作的模型。

```json
{
  "equippedTransform": {
    "meshLocation": [0, 0, 0],
    "meshRotation": [0, 0, 0],
    "meshScale": [1, 1, 1]
  }
}
```

位移依次为 X、Y、Z，单位厘米。旋转依次为 Pitch、Yaw、Roll，单位度。缩放三个轴均需大于零。只填写需要覆盖的字段，省略项保留模板值。构建器会检查模板结构并在写回后核对各轴值。此设置仅作用于装配用网格组件，展示网格和父级挂点保持原配置。请在游戏中完成研发、选择、确认和切换后再核对最终位置。

### 默认握持位置

玩家和 AI 的默认握持位置按新增装备编号查找对应样板的表项。此选择只影响默认握持定位。自定义配件仍需单独检查展示网格、装配网格和局部变换。请分别验证未装配和已装配状态，并在切换视角后复查。
