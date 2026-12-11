# simple_weapon — registry-only demo

**这不是一个可玩武器。** 它只演示三件事：

1. `mod.py` 暴露 `MOD_ID`、`descriptor()`、`register(registry)`；
2. `Weapon` 与 `UIExtension` 的真实字段写法；
3. 中央加载器如何把它识别为 `PARTIAL`（有身份，没有资产操作）。

它**没有**：

- 网格 / 材质 / 骨骼 / 动画；
- 武器 Actor 蓝图与开火/换弹/分发逻辑；
- `Table_gun_data` / `Table_gun_select_table` 行；
- 图标、HUD、菜单控件；
- 任何 `AssetOperation` 或可执行 Pak。

## 如何运行

在仓库根：

```text
python -c "from sdk.weapon_extension_sdk import OriginalAssets, load_module; p=OriginalAssets('research/PTRD/json'); m=load_module('examples/sdk_developers/simple_weapon/mod.py', p, allow_synthetic_descriptor=False); print(m.status, m.descriptor_source, len(m.ui_extensions), m.error_code)"
```

预期：

```text
PARTIAL module 1 None
```

`PARTIAL` 是如实状态：描述符与注册都有效，但没有可合并的资产操作。它**不是**失败，也**不是**可发布。

## 如何用中央 CLI 看到它

```text
python scripts/r7_sdk_merge.py --mods examples/sdk_developers/simple_weapon --original research/PTRD/json --dry-run
```

注意：

- `--mods` 指向包含 `mod.py` 的目录；
- dry-run 不写任何文件；
- 如果只有这一个模块，`ui-plan.json` 会为它临时分配 UI 编号；这些编号**只是本轮计划**，不要抄进真实 Mod。

## 从 demo 到真实 Mod

按顺序补齐：

1. 用 `AssetOperation(op="clone-row")` 添加真实的 `gun_data` 行（带 `source_sha256` 或 `registry.source_sha(...)`）；
2. 添加选择行/信息行/图标等数据；
3. 准备并 Cooked 武器网格、蓝图、动画与分发逻辑（当前 `replace-asset` 对原版资产是拒绝的，需独立的新资产通道）；
4. 用中央分配器生成 UI 编号，不要硬编码；
5. 用 `tests` 与 `--use-fixtures never --strict-descriptors` 验证；
6. 在隔离游戏做人工验收，才可能写 `PUBLISHED_GAME_PASS`。

## 许可证

示例代码为 MIT。它不包含任何第三方模型/贴图；Ravenfield 等第三方资产没有明确再分发许可，禁止装入公开发布 Pak。