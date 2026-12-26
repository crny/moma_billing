# 第三方依赖与许可证声明

本工具仅使用以下开源依赖，打包分发时随附本声明：

| 依赖 | 用途 | 许可证 |
|---|---|---|
| openpyxl | Excel `.xlsx` 读写 | MIT License |
| PyYAML | YAML 配置与模型注册表解析 | MIT License |
| tkinter | 图形界面（Python 标准库） | PSF License |

开发与构建依赖（不随运行时分发）：

| 依赖 | 用途 | 许可证 |
|---|---|---|
| pytest | 自动化测试 | MIT License |
| PyInstaller | 打包为 Windows exe / macOS .app | GPL-2.0-or-later（仅构建期使用，打包产物中的 bootloader 有特殊例外，参见 PyInstaller 官方文档） |

本工具不引入商业授权组件，不需要联网激活；运行期不向外部服务上传任何数据。
