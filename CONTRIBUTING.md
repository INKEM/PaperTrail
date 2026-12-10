# 贡献指南

## 反馈问题

请附上最短复现步骤、预期结果和实际结果。界面问题可以附窗口宽度、主题和局部截图。用样例数据代替私人文献库或会话内容。可以在取得代码的托管仓库提交 Issue，或通过邮件联系维护者。[联系一杯为品](mailto:inkemspace@foxmail.com)

## 验证和提交改动

在仓库根目录运行以下命令。网页命令创建独立测试库，使用临时目录即可随改动重试。

```bash
python3 -B -m unittest discover -s tests
test_dir="$(mktemp -d)"
python3 -B papertrail/cli.py --database "$test_dir/library.sqlite3" web --port 8766
```

如已安装 Ruff，可运行 `ruff check papertrail tests install.py`。界面变更请用桌面和手机宽度检查实际操作，包括起点、目标和返回路径。

提交补丁时说明改动的用户场景、验证结果，以及库结构或数据行为的变化。功能入口、设置项或命令变更时，同步更新 [README](README.md) 或 [命令行与接入指南](docs/usage.md)。可通过所在托管仓库的 Pull Request 或邮件提交补丁。
