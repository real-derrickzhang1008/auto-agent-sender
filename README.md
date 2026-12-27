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

## 核心功能（v0.1）

- **支持客户端（一期）**：
  - `Antigravity` 独立桌面端（`Antigravity.exe`）
  - `Codex` 独立桌面客户端（`Codex.exe` / Windows App）
  - 内部采用 `BaseAgentAdapter` 适配器架构，便于后续扩展其他桌面 Agent。
- **会话选择模式**：
  - **发送到指定对话**：支持自动扫描当前打开的客户端窗口及侧边栏可见对话供下拉选择，也支持手动填写对话标题精确/唯一匹配。
  - **新建对话**：到点后自动点击目标客户端的「新建对话 / New thread」按钮再发送。
- **单次定时调度**：指定精确日期时间执行一次，执行完成后自动归档状态并记录详细日志。
- **非破坏性「定位演练」**：无需实际发送消息即可验证目标窗口、目标对话 / 新建按钮、以及聊天输入框是否都能被准确识别。
- **客户端诊断面板**：实时查看扫描到的窗口及 UIA 控件识别报告，方便排查客户端版本升级带来的界面变动。
- **系统托盘常驻**：关闭主窗口默认最小化到托盘继续后台调度，成功/失败均通过系统托盘通知提示。

## 环境要求

- Windows 10 / 11
- Python 3.10+（已实测兼容 Python 3.14）

## 快速开始

```powershell
# 1. 创建虚拟环境并安装依赖
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 启动桌面程序
.venv\Scripts\python.exe run.py
```

## 运行单元测试

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 项目结构

```text
auto-agent-sender/
├── run.py                                  # 单实例启动入口
├── requirements.txt
├── src/auto_agent_sender/
│   ├── models.py                           # 任务、日志、窗口与结果数据模型
│   ├── storage.py                          # 本地 SQLite 持久化与原子任务认领
│   ├── win32_utils.py                      # 锁屏检测、窗口激活、剪贴板保护与 SendInput
│   ├── uia_engine.py                       # Windows UIA 封装（含 Chromium 懒加载树唤醒）
│   ├── scheduler.py                        # 单次定时任务串行调度器
│   ├── adapters/
│   │   ├── base.py                         # 通用安全发送流程与防歧义匹配器
│   │   ├── antigravity.py                  # Antigravity 桌面客户端适配器
│   │   └── codex.py                        # Codex 独立桌面客户端适配器
│   └── ui/
│       ├── main_window.py                  # 主界面（任务管理 / 执行日志 / 客户端诊断）
│       ├── task_dialog.py                  # 新建与编辑任务弹窗
│       ├── tray.py                         # 系统托盘与消息通知
│       └── theme.py                        # 桌面端样式与内置图标
└── tests/                                  # 单元测试（存储、匹配与防误发保护、调度器）
```

## 使用注意事项

1. **请保持目标客户端运行且不要在 Windows 锁屏状态下期待发送**：Windows 锁屏后安全桌面会阻断所有常规 UI 输入，程序会主动检测并中止任务、记录 `SCREEN_LOCKED` 失败日志。
2. **「发送到指定对话」需保持侧边栏展开**：程序通过 UIA 查找左侧会话栏中的可见对话项进行切换。
3. 首次创建任务后，建议先点击 **「定位演练（不发送）」** 确认窗口、对话与输入框均可被精准识别。

## License

MIT
