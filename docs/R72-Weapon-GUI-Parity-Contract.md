# R7.2 武器 GUI 原版一致性接口与验收规范
日期 2026-11-21。主控规范文件，后续统一融合所必需；这不是宣称实际游戏已通过。

## 目标
新增武器应拥有和原版武器一致的 GUI 功能与交互，区别仅在武器自定义数据和资产。武器 Mod **声明**稳定 ID、图标、预览模型、中文/英文文本、武器说明、武器类别、数值来源、枪械/配件兼容性以及显示专有规则；Weapon/Attachment Extension SDK **负责**注册、动态显示控件构建、从表读取属性并转换成原版可视化、绑定事件、图标/悬停/装备态/HUD、存档兼容和验证。不允许各武器 Mod 分别覆盖原版通用 UI。

最新规则：所有已成功注册的主武器初始解锁，只有配件研发；更大的重型手枪复用原版重手枪的配件已拥有状态，PTRD 基础完整可玩但有选配，PTRS 未来作为独立半自动武器，基础容量 1 发。

## 已查实的资源与当前差异
- Table_gun_data：damage、shooting_delay、shooting_spread、shooting_recoil_up/left/right、shooting_range（厘米）、reload_time、ammo_max/current/pack、gun_image、gun_name、gun_text、weapon_class_path、装备槽；
- Table_gun_select_table：中英文枪械显示名；Table_gun_info_table：8 个 MP_weapon_info_table_Enum 的可视化值（NewEnumerator0..7）。例如原版重手枪行约为 [1, 0.40, 0.22, 0.14, 1, 0.5, 0.71, 0.5]，这些是 GUI 显示比例/通道，不能直接混同原始伤害等绝对数值。具体标签、归一化公式必须从 UI 运行链验证，不能自行线性推断。
- UI_main_weapon_box / UI_main_weapon_select：武器映射、槽位、装备应用、队友武器状态；UI_weapon_box_gun_child_1 / UI_weapon_change_gun_child_1：B1..B6 选枪/中英文名称、Button_info_1..6 悬停和 update_current_weapon_effect、hovered_info_buttom、apply_weapon_change；UI_weapon_box_child_gun_slot / UI_weapon_child_gun_slot：主武器槽图标、名称、启用态、hover、附件状态。
- R7 适配主要克隆原版 B6 行为至 B7/B8，借用未占用的映射 case，原版信息面板不能保证完整；旧版研发 UI 报告甚至明确将新增 B8 的 Button_info_8 隐藏且没有原版信息悬停绑定。现有 Framework UIExtension 只有 display_cn/en、武器/选择行、附加 detail，没有可调用且真实验证的完整 GUI 属性模型。
- gun_image 在 Cooked 内可能是 ImportIndex，不是可随便改写的数值；Mod 声明为可解析/已打包 SoftObjectPath，由 SDK 解析 Import/Dependency，缺图标不能冒充成功。NewEnumeratorN 末尾 N 也不一定是 gun_type 的真实 ordinal，要根据实际枚举和 SDK 锁解析。

## SDK 新展示契约（建议 g2.weapon.gui.v2）
身份：stable weaponId / modId / 冻结 ID lock / gunDataRow / gunInfoRow / gunSelectRow，初始 alwaysAvailable，但资源/编译坏时 fail-closed。
多语言：display_cn / display_en / description_cn/en / category／类别。
媒体：weaponIcon / slotIcon / infoIllustration / previewActor / previewTransform（平移、比例、角度）/ fallback，每条路径检查 Cooked 引用存在。
属性：primaryStats 源自 Table_gun_data，visualStats 源自 Table_gun_info_table，attachmentEffects 和 current runtime 按状态独立处理。伤害、射程、每发延迟、弹匣容量、射速、散布、后坐、装填分别表明单位与变化公式，未知时 BLOCKED_STAT_SOURCE，不得填虚构数值；无限默认备弹/有限特殊弹两态不能用一个常数渲染。
配件：compatibleSlots / ownedAttachments / currentlyEquipped，来自 SDK registry 和现有兼容存档；更大重手枪继承重手枪配件，不再购买同一配件。
交互：hoverInfo / openInfo / select / confirm / cancel / equipped marker / slot icon / weapon preview / HUD / save and reload，均由 SDK 统一绑定到原版等效逻辑；Mod 只提供声明，不能自行接收或覆盖原版按钮。
溯源：每个显示字段有 dataSource（游戏表、Mod 资源、引擎 runtime、推导）和验证状态；无运行时来源时明确 BLOCKED_RUNTIME_STAT_SOURCE。

建议通过旧 Registry 的 Weapon.properties + UIExtension.detail 传入新 presentationSchema 声明，由独立的 v2 适配器兼容旧 Mod；保留原始 SDK 版本并做升级迁移，不在内容 Mod 里重复计算信息条数值。代码接口和模式由 Agent J 完善后主控验收。

## 必须完成的原版等效验收
1. 对同一游戏版本，比较原版 B1..B6 与新增 B7/B8：图标、文字、背景、hover info、信息按钮显隐、属性条、选中/装备状态、确认/取消、键鼠与焦点导航。不得仅凭“新增武器可选择”判通过。
2. 新重手枪 vs 原重手枪：新武器实际数值和信息条相符；可看见并使用相同的已购买配件；弹药 HUD 同时反映默认无限备弹与特殊有限备弹，耗尽回退。
3. PTRD vs 原版狙击枪：独立 icon、介绍、数值条、3D 预览，不得误用狙击枪数据；基础完整性能，附件信息明确且无需购买主枪。
4. PTRS（未来）需独立图标/预览/枪型/描述、初始 1 发与配件容量提升正确显示；未完成资产不准标记可玩。
5. 必须检验 UI_main_weapon_box / UI_main_weapon_select / UI_weapon_box_gun_child_1 / UI_weapon_change_gun_child_1 / UI_weapon_box_child_gun_slot / UI_weapon_child_gun_slot / HUD 的同步性；多于原版固定槽数必须重建/扩容，所有控件具绑定委托，所有可视化相同数值按同一公式显示。
6. UAssetGUI fromJSON-toJSON 读回、Cooked refs、Bytecode offset、DelegateBinding、UI 资源成员、旧存档、游戏运行日志与用户操作逐项验收；失败则禁止融合发布。

## 文件与职责
Agent J 独占新增 scripts/r72_weapon_gui_*.py、tests/r72_weapon_gui/*、docs/R72-AgentJ-WeaponGUIParity.md、build/ReleaseProbe/R72/agent_j/*。G（SDK 政策）、H（配件研发 UI）、I（PTRD/PTRS 配件声明）拥有不同文件范围，不允许并发改 sdk/、frameworks/、原始 Cooked 资产或正式游戏。主控最终只构建一份融合 Pak，保留失败 R7 基线。

当前状态：GUI 门禁已定义，Agent J 执行中；尚未实现或证明原版全界面 parity，不代表已经可以人工验收。

## 主控对 R7 已 Cooked JSON 的新增复核（2026-11-21 02:40，本地实测）

取原始 research/PTRD/json 与 build/ReleaseProbe/R7/main/work/json/patched 两套 JSON，用 Python 按 Exports.ObjectName 比对：

- UI_weapon_box_gun_child_1：原 161 exports，6 个 Button_info_1..6 与 12 条 BndEvt__Button_info_... 悬停处理器；R7 补丁 195 exports，8 个 Button_info_1..8，但悬停处理器**仍只有 12**。新增 Button_info_7 和 Button_info_8 的 Visibility 均显式为 ESlateVisibility::Collapsed。Button_info_8 多处写 Collapsed。
- UI_weapon_change_gun_child_1：结构相同，原 161 exports、6 个 info、12 个 hover；R7 补丁 195 exports、8 个 info、仍只有 12 个 hover。新增 7/8 均 Collapsed。
- UI_weapon_box_child_gun_slot：原和 R7 补丁均 250 exports；这并不能证明新武器图标/数值分支正确，需要逐个验证 update_weapon_image/name 等。
- UI_weapon_child_gun_slot：原 248 exports，但 R7/main/work/json/patched 下**没有**该同名输出；另一武器选择界面仍可能走未扩展资产，需进入主构建单资产唯一输出并实机检查。
- UI_main_weapon_box：原/补丁均 303 exports；UI_main_weapon_select 原/补丁均 527 exports。导出数相同不等于内部函数覆盖了新增武器编号/展示。

**结论：GUI 不一致已有可复现的真实缺陷**，不是用户观感的主观误差。原版 info hover 事件数量不能覆盖新增按钮；如果只克隆行不补 Event/DelegateBinding，会导致 B7/B8 缺少原版详情体验。实现者必须验证新增 info button 的 Visibility、各自 ComponentDelegateBinding、对应 hover/information callback、信息表行、HUD 和双方武器界面，并覆盖所有扩展武器，不能只手修 B7/B8。以上为离线静态证据，还未执行 GUI 游戏实测。
