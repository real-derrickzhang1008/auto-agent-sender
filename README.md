# Auto Agent Sender

一个运行在 Windows 本地的轻量级桌面定时发送程序，支持通过 **桌面 UI 模拟** 与 **官方 CLI 命令行请求** 两种完全合规、零封号风险的方式，按设定时间把预设文本发送给 **Antigravity** 或 **Codex**。

## 设计原则（零封号风险底线）

- **桌面 UI 模拟模式**：100% 通过 Windows 官方 UI Automation（UIA）与标准 Win32 输入模拟完成操作（激活窗口 → 切换指定对话或新建对话 → 聚焦输入框 → 剪贴板粘贴 → 回车发送），不触碰任何账号 Token/Cookie 或未公开协议。
- **CLI 命令行请求模式**：直接调用官方第一方 CLI（`agy` 与 `codex`），无头后台执行，不抢桌面焦点、**支持 Windows 锁屏状态下自动执行**。
- **严格防误发保护**：
  - 桌面 UI 模式下检测到 Windows 锁屏或安全桌面（Winlogon / UAC）立即中止并记录 `SCREEN_LOCKED`。
  - 找不到目标客户端/对话，或关键词同时匹配到多个对话时直接中止并报错，绝不盲发。
  - 单实例互斥锁 + SQLite 原子认领，杜绝多开或崩溃恢复时的重复发送。

## 核心功能（v0.3）

- **双模式浏览器标签页式新建弹窗**：
  - 点击「新建定时任务」后，弹窗顶部以类似浏览器的两个独立标签页清晰区分 **「桌面 UI 模拟」**（蓝色主题）与 **「CLI 命令行请求」**（绿色主题），两页表单完全独立、互不干扰。
- **桌面 UI 模拟（Antigravity / Codex 独立桌面端）**：
  - 自动发现运行中的客户端窗口，仅需选择/扫描「目标对话」或「新建对话」。
  - 粘贴前后自动备份并恢复剪贴板，发送前多次校验前台窗口句柄。
- **CLI 命令行请求（`agy` / `codex` 官方 CLI）**：
  - **两者均支持历史对话扫描与续聊**：
    - `Antigravity CLI (agy)`：扫描 `agy conversations list` 历史会话，通过 `agy --conversation <ID> --print` 续聊或 `agy --print` 新建（CLI 会话库独立于桌面 App）。
    - `Codex CLI (codex)`：只读读取 `~/.codex/state_5.sqlite`（自动过滤内部子代理噪音，与 Codex 桌面端共享历史会话），通过 `codex exec resume <ID> -` 续聊或 `codex exec -` 新建。
  - 支持指定可选工作目录，并把 CLI 回复摘要记录到执行日志中。
- **任务完成后自动关机（含首/二次安全确认）**：
  - 支持自定义延迟倒计时（默认 60 秒）；勾选保存时弹出首次确认，若后续存在其他已启用的待执行定时任务，列出受影响任务并强制二次确认。
  - 仅在真实发送成功时执行 `shutdown /s /t <秒>`；定位演练或发送失败绝不关机，倒计时期间可随时一键取消（`shutdown /a`）。
- **系统托盘常驻与客户端诊断**：
  - 支持非破坏性「定位演练（不发送）」、实时检测桌面窗口控件树以及一键检测官方 CLI 与历史会话。

## 直接下载使用（免装 Python）

前往 [Releases 页面](https://github.com/real-derrickzhang1008/auto-agent-sender/releases) 下载最新 **`AutoAgentSender.exe`**，双击即可运行。数据自动保存在 `.exe` 同级目录 `data\app.db`。

## 从源码运行与自行打包

```powershell
# 源码运行
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe run.py

# 打包独立 EXE（输出位于 dist\AutoAgentSender.exe）
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1

# 运行单元测试
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## License

MIT
