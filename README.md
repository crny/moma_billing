# 模型费用分摊工具

移动云模型服务平台 MoMA 流水与账单费用分摊工具。支持多流水文件、多账单文件、动态新增模型，导出主结果、未分配结果与独立校验报告。

## 安装与运行

### 源码运行（本地最常用）
```bash
# macOS / Linux：一键启动 GUI（首次自动建虚拟环境并安装依赖）
./run_gui.sh

# Windows：双击 run_gui.bat，或命令行执行 run_gui.bat
```

等价的手动方式：
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m moma_billing           # 启动图形界面
python -m moma_billing --version # 查看版本（CLI 模式）
```

> 若使用某些内嵌/定制版 Python 报 `Cannot find a usable init.tcl`，程序已自动从基础 Python 目录补设 `TCL_LIBRARY`/`TK_LIBRARY`；仍异常时可换用 python.org 官方 Python 3.10+ 重建 `.venv`。

### 打包产物
- Windows：解压 `模型费用分摊工具_windows_x64.zip`，运行 `模型费用分摊工具\模型费用分摊工具.exe`（GUI）或 `moma-billing-cli.exe`（CLI）。首次运行若出现 SmartScreen 提示，选择「更多信息 → 仍要运行」。
- macOS：解压 zip 后打开 `模型费用分摊工具.app`；如出现 Gatekeeper 提示，在「系统设置 → 隐私与安全性」中允许。

## 操作流程（GUI）

1. 点击 **导入移动流水/账单**：选择移动提供的文件夹，或批量多选 `.xlsx`（支持多次追加、混放流水与账单、自动分类）。
2. 点击 **导入用户信息**：选择用户信息包中间表（`111.xlsx`，含「在职人员 / 离职人员」两张 Sheet，表头为 `序号 / api_key / 姓名 / 部门 / 是否离职 / 是否公摊`），导入后显示在职/离职/公摊账户数。
3. 查看 **识别预览** 与 **告警明细**：模型清单、账期、明细行数、部门分表数（含「公摊」）、未分配 api_key 数与费用。
4. 点击 **生成分摊报表** → 确认 Sheet 清单与目标路径 → 生成 3 个工作簿，并点击「打开输出目录」。

## CLI 用法

```bash
python -m moma_billing \
  --flows "/path/to/流水与账单文件夹" \
  --users "/path/to/111.xlsx" \
  --out "/path/to/output"
```

可选参数：`--bills`（额外账单目录）、`--config`（指定 config.yaml）、`--overwrite`（覆盖同名输出）、`--version`。

## 输出文件

| 文件 | 内容 |
|---|---|
| `模型费用分摊_<账期>.xlsx` | 仅已分配数据（在职 + 离职 + 公摊）：`用量明细`、`汇总明细`（姓名×月份×model）、各部门独立 Sheet（含「公摊」）、`发财务`、`发行政部` |
| `未分配_<账期>.xlsx` | 仅「在职人员」「离职人员」两表均找不到的 api_key，结构与 222.xlsx 一致；**不计入主结果总额** |
| `校验报告_<账期>.xlsx` | 运行摘要、对账表（已分配/未分配/流水合计/账单实付/差额）、缺项表、告警明细、勾稽检查、部门→Sheet 映射 |

## 配置与新增模型

- 运行期配置与模型注册表位于用户可写目录：
  - Windows：`%APPDATA%\MomaBilling\`
  - macOS：`~/Library/Application Support/MomaBilling/`
  - 可通过环境变量 `MOMA_BILLING_CONFIG_DIR` 或 CLI `--config` 指定其他位置。
- 首次运行自动从程序内只读模板初始化 `config.yaml` 与 `models.yaml`。
- **新增模型**：把新流水 Excel 与新账单 Excel 放入输入目录；若表内已有 `model` 列且费用列完整，可直接运行；否则在 GUI「模型注册表」中补一行（模型标识、显示名、账单规格、订购关系ID、折扣、文件名关键词）并保存，无需重新打包。
- 口径设置（公摊部门名称、token 口径、月份格式、表头笔误开关、对账阈值、差额挂账部门等）在 GUI「口径设置」中调整；完整需求见 `模型费用分摊工具_需求报告.md`。
- **归属规则**：两表任一处出现的 api_key 均属已分配；「是否公摊=是」的 api_key 独立归入「公摊」部门，并在部门分表、`发财务`、`发行政部` 中单列，不做比例分摊；仅两表都不存在的 api_key 才进入未分配工作簿。

## 安全与卸载

- 输出 `用量明细` 含完整 api_key，属内部敏感文件，请妥善保管；日志、告警清单与界面预览中 api_key 脱敏显示。
- 程序全程离线运行，不上传任何数据。
- 卸载时删除程序目录即可；用户配置、日志与历史结果保留在配置目录，可按需手动备份或删除。

## 构建

```bash
pip install -r requirements-dev.txt
# Windows
powershell -File build\build_win.ps1
# macOS
bash build/build_mac.sh
```

GitHub Actions 已提供 `.github/workflows/build-windows.yml` 与 `build-macos.yml`，推送 `v*` 标签或手动触发即可产出 zip 与 Release。

本机已实测完成的 macOS arm64 产物位于 `dist/模型费用分摊工具_macos_arm64.zip`（含 GUI `模型费用分摊工具` 与 CLI `moma-billing-cli`）。Windows exe 需在 Windows 环境或 GitHub Actions `build-windows.yml` 中构建。
