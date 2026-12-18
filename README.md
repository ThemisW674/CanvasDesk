# CanvasDesk

CanvasDesk 是一个支持 AI 辅助搭建的低代码工作台。你可以在画布上组合表格、筛选器、图表和按钮，把它们连接到数据源，再将项目发布为独立运行包。

当前版本为 **0.8.0 公开源码版**，包含离线搭建器、本地项目中心、通用扩展和 macOS / Windows 桌面端源码。

## 快速开始

下载并解压仓库，双击 [搭建器 HTML](prototypes/canvasdesk-builder-v1.html) 即可试用。需要更多积木时，在「资源 → 附属组件管理」选择仓库中的 `extensions` 文件夹。只挂载自己信任的扩展。

如需持久化项目并体验数据联动，在仓库根目录使用 Python 3.10 或更高版本启动项目中心。

```sh
python3 -B server/run.py --projects
```

打开 [本机项目中心](http://127.0.0.1:28600/)，新建 SQLite 项目。SQLite 模式只需 Python 标准库。按 Ctrl+C 停止服务。

想看一个可编辑的例子，可以保持项目中心运行，在另一个终端从仓库根目录执行以下命令。它会创建使用模拟数据的站点分析项目，输出编辑和运行链接。

```sh
python3 -B scripts/create_traffic_demo.py --port 28600
```

## 数据与使用边界

- 可选 PostgreSQL 驱动见 [后端依赖](server/requirements.txt)。通过本地环境变量 `CANVASDESK_PROJECT_PG` 指定专用连接。
- AI 助手需要自行配置模型服务或本机 CLI。提交给外部模型前检查内容，应用生成的修改前先核对提案。
- 仓库不附带账号、密钥、项目数据库或内部业务包。请将本机服务限于受信任环境。导出项目前检查所选数据范围、连接地址和自定义代码。
- [积木能力与组合示例](docs/block-capabilities.html) 和 [结构化清单](docs/block-capabilities.json) 介绍各类积木的输入、输出和限制。

## 桌面端构建

两端都需要 Rust stable、Python 3.10+ 和对应平台的编译工具。构建时需要联网获取依赖，输出目录为 `dist/`。

macOS 安装 Xcode Command Line Tools 后执行以下命令。

```sh
python3 -m venv build/desktop/venv
build/desktop/venv/bin/python -m pip install -r desktop/requirements.txt
build/desktop/venv/bin/python desktop/build.py
```

Windows 需要 MSVC C++ 构建工具、Windows SDK、Rust MSVC 工具链及 Python 启动器。在开发者 PowerShell 中执行 `.\desktop\build-windows.ps1`。

## 验证

```sh
python3 -B scripts/check_projects.py
python3 -B scripts/check_studio.py
```

默认验证 SQLite。仅在使用可丢弃的独立测试数据库时设置 `CANVASDESK_TEST_PG`。
