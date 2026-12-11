# G2Depart 1.0.54 构建基线

G2Depart 1.0.54 由原版主 Pak 和官方 `G2_depart-WindowsNoEditor_0_P.pak` 组成。混合编译器校验两个文件的 SHA-256，读取补丁的成员和删除记录，再按实际挂载顺序从补丁或主 Pak 提取每个所需文件。

使用 UE4.27.2 的 UnrealPak 读取官方补丁，使用 repak 0.2.3 读取原版主 Pak并写出融合 Pak。补丁目录的 Unicode 路径通过 UTF-8 读取。未覆盖资产继续复用旧解码缓存，覆盖资产的缓存键包含补丁及 UnrealPak 的指纹。

`sdk.author_cli init` 默认生成 1.0.54 声明。`doctor` 校验本地安装和工具。完整的两包构建命令见 [混合示例](../examples/mixed-1.0.54/README.md)。构建回执保存两份原版输入及工具的指纹。

托管激活检测隔离回执中的版本、主 Pak 和官方补丁，并使用补丁优先级更高的 `G2SDK_Managed_1_P.pak`。1.0.52 的旧候选仍可在匹配的未打补丁隔离环境复现。历史单类构建命令继续使用各自的原版基线。
