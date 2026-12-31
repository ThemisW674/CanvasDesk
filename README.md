# CanvasDesk

用一句话向 AI 描述布局，再把表格、图表、筛选器和操作按钮组合成可以实际录入、查询和发布的业务工作台。

**[下载已发布的 0.8.1 试用版](https://github.com/ThemisW674/CanvasDesk/releases/tag/v0.8.1)** · [用三笔合同试搭台账](#用三笔合同试搭台账) · [从源码运行](#从源码运行) · [积木能力清单](docs/block-capabilities.json)

![CanvasDesk 的两个示例，ETF 行情看板与合同回款台账](docs/canvasdesk-demo.gif)

[单独查看 60 秒演示](docs/canvasdesk-demo.gif) · 开场静止 10 秒，播放一遍后停在两个成品的对比画面。

- **前 30 秒 · ETF 行情看板**　输入参考网址和需求，查看 AI 布局提案，切换图表和表格样式，再添加 CSV 导出按钮。
- **后 30 秒 · 合同回款台账**　粘贴明细，拖动字段调整顺序和列宽。筛出待跟进的合同，登记新回款，观察统计卡同步更新。

演示取自 Mac 客户端，使用模拟数据。ETF 图表由自定义代码积木实现，AI 环节回放了预先准备的布局提案。演示中的两个项目未随安装包预置。

## 当前源码 · 0.9.44

打开「模板 → 设计广场」即可浏览 8 套工作台模板、16 个积木样板和设计参考。点「导入」可联网更新[官方样板](https://github.com/ThemisW674/CanvasDesk-Blocks/blob/main/templates/workbenches.cdkit.json)，也可直接打开本机样板包。已导入的内容可以离线复用。

投稿与审核暂未开放。现有草稿和待发送内容保留在本机。高级积木仍可在「资源 → 附属组件管理」检查更新、安装和回退。编辑画布时改动自动保存，点「完成」结束搭建。

本页下方的桌面试用包仍为 0.8.1。体验最新功能请使用[当前源码](#从源码运行)或[自行构建](#桌面端构建)。

## 下载与启动

桌面版内含本地服务，使用 SQLite 时无需安装 Python、Docker 或数据库。选择适合自己电脑的 ZIP，下载后完整解压。

| 平台 | 下载 | 如何打开 |
| --- | --- | --- |
| Windows x64 | [CanvasDesk 0.8.1 · Windows](https://github.com/ThemisW674/CanvasDesk/releases/download/v0.8.1/CanvasDesk-0.8.1-windows-x64.zip) | 双击 `CanvasDesk.exe`，保留旁边的 `engine` 目录。系统需要 WebView2 运行时。 |
| Mac · Apple 芯片 | [CanvasDesk 0.8.1 · macOS](https://github.com/ThemisW674/CanvasDesk/releases/download/v0.8.1/CanvasDesk-0.8.1-macos-arm64.zip) | 将 `CanvasDesk.app` 拖入「应用程序」后打开。此包不适用于 Intel Mac。 |

试用包没有商业发行签名。Mac 版采用本地签名，未经 Apple 公证。系统可能提示无法验证开发者。请先核对下载来源和 [SHA-256 校验值](https://github.com/ThemisW674/CanvasDesk/releases/download/v0.8.1/SHA256SUMS.txt)，遵循设备的安全策略。

第一次打开可以先试搭。需要保留成果时，点「保存为项目」，选择 SQLite。以后从项目中心继续编辑。关闭主窗口后后台仍可运行，可在系统托盘或 Mac 菜单栏选择「打开项目数据目录」或「退出并停止后台」。升级前先退出并备份数据目录。

## 安装和更新高级积木

在项目编辑器打开「资源 → 附属组件管理」，选择官方 [CanvasDesk-Blocks](https://github.com/ThemisW674/CanvasDesk-Blocks)，点「检查更新」，核对版本后选择「安装并挂载」或「更新整库」。首次使用需要联网。启用启动检查只会提醒，安装仍需确认。后台能力按需单独启用。

图表、视图和流程按同一份签名整库更新。项目保留当前及上一份在线版本，可回退。首次安装后可切回内置版。已发布项目和导出包保留发布时的在线版本。离线时可使用已安装版本，也可选择本地文件夹。镜像须保留官方签名，第三方组件请走独立的组件源入口。

## 用三笔合同试搭台账

1. 进入已保存项目的搭建页，打开「数据模型 → 新建模型」，命名为「合同回款」。
2. 按下表定义字段，点击「保存模型」。英文键用来绑定积木和公式。

| 显示名 | 英文键 | 类型 |
| --- | --- | --- |
| 项目名称 | `name` | 文本 |
| 回款状态 | `status` | 文本 |
| 合同额 | `budget` | 数值 |
| 已回款 | `actual` | 数值 |

3. 点模型旁的「导入」，粘贴以下内容并确认。金额单位为万元。

```csv
项目名称,回款状态,合同额,已回款
园区能耗监测,待跟进,50,20
冷链调度平台,待跟进,30,10
云端报表服务,待跟进,20,10
```

4. 点「加入画布」，从「字段排版」拖动字段，拖动列边界调整宽度。启用金额列求和后，合同额合计应为 **100**，已回款合计为 **40**。
5. 把第一笔已回款从 20 改为 40，保存记录。已回款合计应变为 **60**。若要复现演示里的回款率卡片，可再添加指标卡组，绑定这张表，按已回款合计除以合同额合计计算。
6. 等待自动保存完成，再打开运行页核对。准备分发时，在「版本管理」选择空库、数据副本或继续连接原库。独立运行包的启动方式见[运行说明](scripts/runtime/README.md)。

## 从源码运行

**只体验画布**　[下载源码](https://github.com/ThemisW674/CanvasDesk/archive/refs/heads/main.zip)并解压，双击 [canvasdesk-builder-v1.html](prototypes/canvasdesk-builder-v1.html)。可在「资源 → 附属组件管理」挂载仓库中的 `extensions` 目录。只加载可信来源的代码。

**运行项目中心**　在仓库根目录使用 Python 3.10 或更新版本执行以下命令。

```sh
python3 -m pip install -r server/requirements.txt
python3 -B server/run.py --projects
```

访问 [本机项目中心](http://127.0.0.1:28600/)。默认使用 SQLite，项目数据保存在 `data/projects/`。按 Ctrl+C 停止服务。

**创建站点分析示例**　保持项目中心运行，在仓库根目录另开终端执行以下命令。每次运行会新建一个可编辑项目，并输出运行和编辑链接。

```sh
python3 -B scripts/create_traffic_demo.py --port 28600
```

## 数据与使用边界

- 可选 PostgreSQL 驱动见 [后端依赖](server/requirements.txt)。通过本地环境变量 `CANVASDESK_PROJECT_PG` 指定专用连接。
- AI 助手需要自行配置模型服务或本机 CLI。提交给外部模型前检查内容，应用生成的修改前先核对提案。
- 仓库不附带账号、密钥、项目数据库或内部业务包。请将本机服务限于受信任环境。导出项目前检查所选数据范围、连接地址和自定义代码。
- [积木能力与组合示例](docs/block-capabilities.html) 和 [结构化清单](docs/block-capabilities.json) 介绍各类积木的输入、输出和限制。

## 桌面端构建

从本仓库构建的桌面版优先直连官方积木仓库。网络暂时不可用时，会尝试 jsDelivr 和本地缓存。自行构建时可将环境变量 `CANVASDESK_BLOCKS_REPO` 设为空字符串来关闭镜像。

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
