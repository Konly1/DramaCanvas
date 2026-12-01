# 剧情画布

剧情画布（DramaCanvas）是一套本地优先、不绑定特定供应商的四阶段 AI 视频与漫剧创作工作台：分镜 → 生图 → 生视频 → 交付。仓库不含私有项目库、环境文件、数据库、QA 记录、缓存或日志。

## Windows 下载、解压、双击启动

1. [下载项目 ZIP](https://github.com/Konly1/DramaCanvas/archive/refs/heads/main.zip)，解压到可正常写入的文件夹（右键 ZIP，选择“全部解压缩”）。不要直接在 ZIP 预览窗口中双击文件。
2. 确认已安装 Python 3.10 或更高版本，以及 Microsoft Edge 或 Google Chrome。启动脚本不会下载或安装二者。
3. 双击 `Start-DramaCanvas.bat` 打开工作区。首次运行会在 `.bat` 同目录创建 `local-library\MyProject`；之后运行会重新打开同一个已保存的项目。
4. 双击 `Start-Demo.bat` 启动内置演示，不会改动你已保存的工作区。

启动脚本会创建本地 `local-library` 目录，启动仅监听回环地址的独立服务器，不复用已有服务器或端口。工作期间请保持终端窗口打开。在终端按 Ctrl+C 可停止本地服务，Python 进程和服务器会一起停止。停止后再次双击 `.bat`，会重新打开之前保存的项目。如果 Python 无法启动或异常退出，终端会暂停，便于阅读提示。

## 当前进度

分镜与生图（写好的任务单交给外部工具，出图后手动回填）已实现并经过人工验证；生视频与交付仍属部分完成/原型能力，尚不构成完整的制作流程。

## 环境要求

- Windows 10/11（桌面启动器使用已安装的 Edge 或 Chrome，以 `--app` 模式运行）。
- Python 3.10+（仅标准库；无第三方运行时依赖）。
- Node.js 可选，仅用于前端语法与 Markdown 回归检查。
- 解压后无需额外安装运行时包，也无需模型 API 密钥、云服务或构建步骤。

## 启动

创建本地库目录，然后以显式库路径和显式启动模式启动：

```bash
mkdir local-library
python launch_app.py --library ./local-library --new MyProject
python launch_app.py --library ./local-library --open ./local-library/MyProject
```

可选演示项目：

```bash
python launch_app.py --library ./local-library --demo
```

说明：

- `--library` 必填。`--new`、`--open` 和 `--demo` 互斥，必须且只能提供一个。
- `--port` 可选。默认值 `0` 会让操作系统分配一个空闲的回环端口；已占用的端口绝不会被复用。
- 服务器只绑定 `127.0.0.1`。启动器会启动自己的服务器和浏览器子进程，不复用已有的后台进程。
- 启动器会拒绝保留的默认库路径 `.drama_canvas/library` 以及与其重叠的任何路径，因此不会打开私有或误建的默认库。
- 如果未安装 Edge 或 Chrome，启动器会停止，并打印手动执行 `msedge.exe --app=...` 的提示。它绝不会下载或安装浏览器。

直接启动服务器入口的用法相同：

```bash
python app.py --library ./local-library --new MyProject
python app.py --library ./local-library --open ./local-library/MyProject
```

## 测试

Python 测试：

```bash
python3 -B -m unittest discover -s tests -q
python3 -B -m unittest tests.test_launch_app -q
```

前端检查：

```bash
node --check web/app.js
node --check web/image-workspace.js
node tests/test_script_markdown.js
```

历史基线仅供参考，请以你在当前环境运行上述命令的实际输出为准。

## 架构

```text
app.py                        本地回环 HTTP 服务器与 API 路由
canvas_project.py             项目库、分集隔离与 SQLite 索引
canvas_shots.py               镜头增删改查、排序、软删除、生成条次/版本逻辑
canvas_storyboard_formats.py  XLSX/CSV 分镜导入导出；PDF 经浏览器打印
canvas_import.py              批量导入试运行校验与提交
canvas_assets.py              公共资产（角色/场景/道具）与图片元数据
canvas_generation.py          供应商中立的生图任务交接与供应商抽象
canvas_archive.py             结构化资产归档与收件箱分拣
canvas_seams.py               相邻镜头接缝帧检查与绑定
canvas_delivery.py            交付缺口检查、快照与 DaVinci 工程骨架
mcp_canvas.py                 MCP 协议服务器接口
launch_app.py                 Edge/Chrome --app 桌面启动器，仅回环地址
web/                          零构建 HTML/CSS/JS 前端
tests/                        Python 与 JavaScript 回归测试
demo/                         小型合成演示资产
docs/                         项目构想与阶段性成果报告
```

每个项目都保留自己的 `.canvas/index.sqlite3` 元数据索引和结构化媒体目录（`镜头图片/<EP>/<shot>/`、`镜头视频/<EP>/<shot>/`、收件箱暂存区）。文件仍可通过资源管理器和 DaVinci Resolve 读取。前端是纯 HTML/CSS/JS，没有打包器。数据访问保持在本地；MCP 接口将同一项目数据暴露给外部代理。

## 协作

欢迎在专业前端交互设计、AI 图像/视频管线、ComfyUI 或供应商适配器、DaVinci Resolve 交换（XML/EDL）以及桌面打包方面参与协作。当前状态与路线图见阶段性成果报告：[DramaCanvas 项目构想与阶段性成果报告书](docs/DramaCanvas-项目构想与阶段性成果报告书.md)。

本仓库不包含私有项目数据。`.drama_canvas` 只是保留路径，用于拦截误开的默认库；请始终传入你自己可写的 `--library` 目录。
