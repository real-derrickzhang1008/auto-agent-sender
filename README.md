# Auto Agent Sender

一个运行在 Windows 本地的轻量级桌面定时发送程序，用于按设定时间将文字内容通过 **Antigravity** 或 **Codex** 独立桌面客户端的聊天输入框发送给对应 Agent。

## 设计原则（零封号风险底线）

- **100% 纯本地桌面 UI 模拟**：仅通过 Windows 官方 UI Automation（UIA）与标准 Win32 输入模拟完成操作（激活目标窗口 → 切换指定对话或新建对话 → 聚焦聊天输入框 → 剪贴板粘贴 → 回车发送），与人工在官方客户端内手动发消息完全等价。
- **零账号凭据与私有协议接触**：绝不读取 Cookie/Token、绝不逆向或调用未公开 API、绝不向目标进程注入或篡改客户端文件。
- **严格防误发保护**：
  - **锁屏自动中止**：检测到 Windows 锁屏或安全桌面（Winlogon / UAC）时立即中止任务、记录失败日志并弹出系统托盘提醒。
  - **歧义拒绝机制**：如果目标客户端未打开、多窗口未指定、侧边栏找不到目标对话，或关键词同时匹配到多个对话，程序直接中止并报错，**绝不猜选或盲发到错误对话**。
  - **焦点实时校验**：粘贴与按下发送前都会再次校验前台窗口句柄，防止中途切窗导致误发。
  - **剪贴板保护**：粘贴前自动备份系统剪贴板文本并在发送后恢复。
  - **单实例防重发**：全局互斥锁 + SQLite 原子认领，杜绝多开或崩溃恢复时的重复发送。

## 核心功能（v0.2）

- **支持客户端（一期）**：
  - `Antigravity` 独立桌面端（`Antigravity.exe`）
  - `Codex` 独立桌面客户端（Windows `OpenAI.Codex` App / `Codex.exe`）
  - 内部采用 `BaseAgentAdapter` 适配器架构，便于后续扩展其他桌面 Agent。
- **会话选择模式**：
  - **发送到指定对话**：支持自动扫描当前打开的客户端窗口及侧边栏可见对话供下拉选择，也支持手动填写对话标题精确/唯一匹配。
  - **新建对话**：到点后自动点击目标客户端的「新建对话 / 在项目外开启新聊天」按钮再发送。
- **单次定时调度**：指定精确日期时间执行一次，执行完成后自动归档状态并记录详细日志。
- **任务完成后自动关机（含双重安全确认）**：
  - 支持在任务中勾选「任务完成后自动关机」并自定义倒计时秒数（默认 60 秒）。
  - 保存勾选自动关机的任务时，会先弹窗要求**首次确认**；若该任务时间之后还存在其他已启用的待执行定时任务，会列出受影响任务并强制弹出**二次确认**（避免误关机导致后续任务无法执行）。
  - 仅在真实发送成功时调用系统 `shutdown /s /t <秒>`；定位演练、锁屏中止或发送失败均不会关机，且关机倒计时期间可随时在置顶提示框、主窗口顶栏或托盘菜单一键「取消待执行关机（`shutdown /a`）」。
- **非破坏性「定位演练」与客户端诊断**：无需实际发送即可验证目标窗口、目标对话 / 新建按钮、聊天输入框识别情况。
- **系统托盘常驻**：关闭主窗口默认最小化到托盘继续后台调度，成功/失败均通过系统托盘通知提示。

## 直接下载使用（推荐，免装 Python）

前往本仓库的 [Releases 页面](https://github.com/real-derrickzhang1008/auto-agent-sender/releases) 下载最新版的 **`AutoAgentSender.exe`**，双击即可运行。

- 所有任务与执行日志自动保存在 `AutoAgentSender.exe` 同级目录下的 `data\app.db` 中，重启不丢失。

## 从源码运行与自行打包

### 环境要求
- Windows 10 / 11
- Python 3.10+（已实测兼容 Python 3.14）

### 源码运行

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe run.py
```

### 打包为独立 EXE

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
# 生成的可执行文件位于 dist\AutoAgentSender.exe
```

### 运行单元测试

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 项目结构

```text
auto-agent-sender/
├── run.py                                  # 单实例启动入口（兼容 PyInstaller 冻结路径）
├── build_exe.ps1                           # Windows 独立 EXE 一键打包脚本
├── assets/app.ico                          # 应用多分辨率图标
├── requirements.txt
├── src/auto_agent_sender/
│   ├── models.py                           # 任务、日志、窗口与结果数据模型
│   ├── storage.py                          # 本地 SQLite 持久化、自动迁移与后续任务冲突查询
│   ├── win32_utils.py                      # 锁屏检测、窗口激活、剪贴板保护、SendInput 与系统关机/取消
│   ├── uia_engine.py                       # Windows UIA 封装（含 Chromium 懒加载树唤醒）
│   ├── scheduler.py                        # 单次定时任务串行调度器与自动关机触发保护
│   ├── adapters/
│   │   ├── base.py                         # 通用安全发送流程与防歧义匹配器
│   │   ├── antigravity.py                  # Antigravity 桌面客户端适配器
│   │   └── codex.py                        # Codex 独立桌面客户端适配器
│   └── ui/
│       ├── main_window.py                  # 主界面（任务管理 / 执行日志 / 客户端诊断 / 关机倒计时取消弹窗）
│       ├── task_dialog.py                  # 新建与编辑任务弹窗（含自动关机首/二次确认）
│       ├── tray.py                         # 系统托盘、通知与一键取消关机
│       └── theme.py                        # 浅色高对比度调色板与全局样式（免疫 Windows 深色模式异常）
└── tests/                                  # 单元测试（存储、匹配与防误发、调度器、自动关机与双重确认）
```

## 使用注意事项

1. **请保持目标客户端运行且不要在 Windows 锁屏状态下期待发送**：Windows 锁屏后安全桌面会阻断所有常规 UI 输入，程序会主动检测并中止任务、记录 `SCREEN_LOCKED` 失败日志（不会触发关机）。
2. **「发送到指定对话」需保持侧边栏展开**：程序通过 UIA 查找左侧会话栏中的可见对话项进行切换。
3. 首次创建任务后，建议先点击 **「定位演练（不发送）」** 确认窗口、对话与输入框均可被精准识别。

## License

MIT
