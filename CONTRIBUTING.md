# 贡献与验证

从默认分支创建工作分支。提交 SDK 代码时同时更新关联的公开文档或示例，并注明适用的游戏和 SDK 版本。接口改动应有最小可复现的离线测试，并保持稳定 ID 与存档兼容。

```powershell
python -m pip install -r requirements-dev.txt
python -B -m pytest
```

GitHub Actions 使用合成夹具验证可离线运行的 SDK、管理器及文档测试。需要原版游戏、编辑器或本地旧资产夹具的验证在隔离环境运行，在变更说明中附上结果与适用范围。
具备对应资产及工具的开发者可用 `python -B -m pytest -o addopts="" <测试文件>` 显式启用本地用例。默认离线范围见 [pytest.ini](pytest.ini)。

提交前检查 Git 暂存区。只提交工程源码、自制示例和文档。游戏目录、原版资产、运行时融合 Pak、存档、构建目录、机器配置、密钥和日志请留在本地。报告问题时使用最小合成示例。
