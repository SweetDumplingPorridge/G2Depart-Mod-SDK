# G2Depart 1.0.54 混合声明示例

Alpha 声明角色、武器和每日击杀委托。Beta 声明配件及带依赖的天赋树。两包使用不同命名空间，融合器共享内容锁并为这组内容生成一个 Pak。

在 SDK 根目录运行。游戏主 Pak、官方 1.0.54 补丁 Pak、UE4.27.2 的 UnrealPak、repak 0.2.3 与 UAssetGUI 1.1.0 均使用自己安装的文件。

```powershell
New-Item -ItemType Directory -Path .\scratch -Force | Out-Null
python -B -m sdk.author_cli package .\examples\mixed-1.0.54\alpha --declarations-only --output .\scratch\alpha.g2mod
python -B -m sdk.author_cli package .\examples\mixed-1.0.54\beta --declarations-only --output .\scratch\beta.g2mod
python -B -m sdk.author_cli build-mixed .\scratch\alpha.g2mod .\scratch\beta.g2mod `
    --stock-pak "$stockPak" --official-patch-pak "$officialPatch" --unrealpak "$unrealPak" `
    --repak "$repak" --uassetgui "$uassetgui" --stock-cache .\scratch\stock-cache `
    --output "$PWD/scratch/fusion"
```

主 Pak 与原名官方补丁位于同一目录时，可省略 `--official-patch-pak`。构建输出目录必须为新路径，缓存可跨构建复用。融合回执保存主 Pak、官方补丁与工具的指纹。混合候选应安装到具备同一官方补丁和独立存档的隔离运行目录。
