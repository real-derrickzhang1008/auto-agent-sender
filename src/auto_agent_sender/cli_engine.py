from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import time
from typing import Callable, Optional, Sequence

from .models import (
    AgentType,
    CLIConversationItem,
    ScheduledTask,
    SendResult,
    TargetMode,
)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# Matches `agy conversations list` data rows:
# ID (UUID)   SIZE (e.g. 1.4 MB)   MODIFIED (YYYY-MM-DD HH:MM)   STATUS   TITLE
_AGY_ROW_RE = re.compile(
    r"^(?P<id>[0-9a-fA-F-]{36})\s+"
    r"(?P<size>\S+\s+\S+)\s+"
    r"(?P<modified>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+"
    r"(?P<status>\S+)\s+"
    r"(?P<title>.+?)\s*$"
)

_MAX_LOG_OUTPUT_CHARS = 6000


def _normalize(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _clean_windows_path(raw: str) -> str:
    cleaned = (raw or "").strip()
    if cleaned.startswith("\\\\?\\"):
        cleaned = cleaned[4:]
    return cleaned


def _format_unix_ts(ts: object) -> str:
    try:
        val = int(ts)
        if val > 10_000_000_000:
            val = val // 1000
        return datetime.fromtimestamp(val).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ""


def _format_iso_ts(raw: str) -> str:
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return raw[:16].replace("T", " ")


def _clip_tail(text: str, limit: int = _MAX_LOG_OUTPUT_CHARS) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"...(前面已省略 {len(text) - limit} 字符)...\n" + text[-limit:]


def _is_thread_writer_conflict(text: str) -> bool:
    low = text.lower()
    return "thread-store conflict" in low or "already has an active writer" in low


def extract_cli_error_summary(stderr: str, stdout: str, returncode: int) -> tuple[str, str]:
    """Return (concise_headline, full_diagnostic_detail) without chopping off trailing errors."""
    combined = "\n".join(part for part in (stderr.strip(), stdout.strip()) if part).strip()
    low = combined.lower()

    hint = ""
    if _is_thread_writer_conflict(combined):
        hint = "会话写入锁冲突（该会话正由桌面客户端或其他进程持有写入锁）"
    elif any(k in low for k in ("usage limit", "rate limit", "too many requests", "quota", "429")):
        hint = "账号额度已达上限或触发频率限制"
    elif any(k in low for k in ("not logged in", "unauthorized", "authentication", "401", "please sign in")):
        hint = "CLI 登录状态已失效，请先重新登录官方 CLI"

    # Pick the most informative non-banner error line (searching from the end so real errors win)
    lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
    error_line = ""
    for ln in reversed(lines):
        ln_low = ln.lower()
        if any(
            k in ln_low
            for k in ("error", "failed", "conflict", "limit", "denied", "exception", "fatal", "invalid", "not found")
        ):
            error_line = ln
            break
    if not error_line and lines:
        error_line = lines[-1]

    if hint and error_line:
        headline = f"{hint} | {error_line[:240]}"
    elif hint:
        headline = hint
    elif error_line:
        headline = error_line[:260]
    else:
        headline = f"退出码 {returncode}（无错误输出）"

    sections: list[str] = [headline]
    if stderr.strip():
        sections.append(f"\n[STDERR]\n{_clip_tail(stderr, 3500)}")
    if stdout.strip():
        sections.append(f"\n[STDOUT]\n{_clip_tail(stdout, 2000)}")
    return headline, "\n".join(sections)


def parse_agy_conversations_output(stdout: str) -> list[CLIConversationItem]:
    """Parse stdout of `agy conversations list --limit 0 --sort age`, sorted newest-first."""
    items: list[CLIConversationItem] = []
    for line in stdout.splitlines():
        m = _AGY_ROW_RE.match(line.strip())
        if not m:
            continue
        items.append(
            CLIConversationItem(
                session_id=m.group("id").strip(),
                title=m.group("title").strip(),
                updated_at=m.group("modified").strip(),
                status=m.group("status").strip(),
            )
        )
    items.sort(key=lambda x: x.updated_at, reverse=True)
    return items


def match_cli_conversation(
    items: Sequence[CLIConversationItem],
    target_session_id: str,
    target_title: str,
) -> tuple[Optional[CLIConversationItem], str, str]:
    """Resolve a target CLI conversation deterministically. Never guesses on ambiguity."""
    sid = target_session_id.strip()
    raw_title = target_title.strip()

    if not sid and _UUID_RE.match(raw_title):
        sid = raw_title

    if sid:
        for item in items:
            if item.session_id.lower() == sid.lower():
                return item, "", ""
        if _UUID_RE.match(sid):
            return CLIConversationItem(session_id=sid, title=raw_title or sid), "", ""
        return None, "CONVERSATION_NOT_FOUND", f"未找到 CLI 会话 ID「{sid}」"

    if not raw_title:
        return None, "CONVERSATION_NOT_FOUND", "未指定目标 CLI 历史对话"

    exact = [c for c in items if c.title.strip() == raw_title]
    if len(exact) == 1:
        return exact[0], "", ""
    if len(exact) > 1:
        return (
            None,
            "CONVERSATION_AMBIGUOUS",
            f"存在多个同名 CLI 历史对话「{raw_title}」（共 {len(exact)} 条），请在下拉列表中点选具体记录以绑定唯一会话 ID",
        )

    norm_t = _normalize(raw_title)
    norm_exact = [c for c in items if _normalize(c.title) == norm_t]
    if len(norm_exact) == 1:
        return norm_exact[0], "", ""
    if len(norm_exact) > 1:
        return (
            None,
            "CONVERSATION_AMBIGUOUS",
            f"存在多个标题相同的 CLI 历史对话「{raw_title}」（共 {len(norm_exact)} 条），请从扫描列表选择绑定具体 ID",
        )

    substr = [c for c in items if norm_t in _normalize(c.title) or norm_t in _normalize(c.display_label())]
    if len(substr) == 1:
        return substr[0], "", ""
    if len(substr) > 1:
        preview = "、".join(f"「{c.title[:24]}」" for c in substr[:4])
        return (
            None,
            "CONVERSATION_AMBIGUOUS",
            f"关键词「{raw_title}」同时匹配到 {len(substr)} 条 CLI 对话（{preview}），请从扫描列表直接选择",
        )

    return None, "CONVERSATION_NOT_FOUND", f"未在 CLI 历史记录中找到对话「{raw_title}」"


class BaseCLIRunner(ABC):
    """Official first-party CLI runner supporting headless background execution and history resume."""

    agent_type: AgentType
    cli_label: str
    supports_history: bool = True

    def __init__(
        self,
        subprocess_runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        timeout_seconds: int = 3600,
    ) -> None:
        self._run = subprocess_runner
        self.timeout_seconds = timeout_seconds

    @abstractmethod
    def find_executable(self) -> Optional[str]:
        """Locate the official CLI executable on this machine."""

    @abstractmethod
    def list_history(self, limit: int = 80) -> list[CLIConversationItem]:
        """Return recent saved CLI conversations (newest first)."""

    @abstractmethod
    def build_command(
        self,
        exe_path: str,
        task: ScheduledTask,
        resolved_session: Optional[CLIConversationItem],
        effective_cwd: Optional[str],
    ) -> tuple[list[str], Optional[str]]:
        """Return (argv, optional_stdin_text) for the official CLI command."""

    def try_handle_nonzero_fallback(
        self,
        exe_path: str,
        task: ScheduledTask,
        resolved_session: Optional[CLIConversationItem],
        effective_cwd: Optional[str],
        failed_proc: subprocess.CompletedProcess,
        matched_conv_label: str,
    ) -> Optional[tuple[bool, str, str]]:
        """Optional hook for subclass-specific official CLI recovery (e.g., Codex queue on active writer lock).

        Return None to keep the original error, or (success, error_code, detail).
        """
        return None

    def diagnose_cli(self) -> str:
        exe = self.find_executable()
        if not exe:
            return f"{self.cli_label}: 未检测到已安装的官方 CLI 可执行文件"
        try:
            items = self.list_history(limit=15)
            lines = [
                f"CLI 类型: {self.cli_label}",
                f"可执行文件: {exe}",
                f"历史记录支持: {'支持' if self.supports_history else '不支持'}",
                f"最近历史对话 ({len(items)} 条，按时间倒序):",
            ]
            for idx, item in enumerate(items[:10], start=1):
                lines.append(f"  {idx}. {item.display_label()}")
            if not items:
                lines.append("  (暂无历史记录)")
            return "\n".join(lines)
        except Exception as exc:
            return f"{self.cli_label} ({exe}) 历史记录读取异常：{exc}"

    def execute_send(self, task: ScheduledTask, dry_run: bool = False) -> SendResult:
        started = time.monotonic()

        def _done(
            success: bool,
            error_code: str = "",
            detail: str = "",
            matched_conv: str = "",
        ) -> SendResult:
            return SendResult(
                success=success,
                dry_run=dry_run,
                error_code=error_code,
                detail=detail,
                matched_window=f"CLI ({self.cli_label})",
                matched_conversation=matched_conv,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        exe = self.find_executable()
        if not exe:
            return _done(
                False,
                error_code="CLI_NOT_FOUND",
                detail=f"未在本机找到 {self.cli_label} 可执行文件，请先安装并登录官方 CLI",
            )

        custom_cwd = task.working_dir.strip()
        if custom_cwd and not Path(custom_cwd).is_dir():
            return _done(
                False,
                error_code="INVALID_WORKING_DIR",
                detail=f"指定的工作目录不存在：{custom_cwd}",
            )

        resolved_session: Optional[CLIConversationItem] = None
        matched_conv_label = "(新建 CLI 对话)"

        if task.target_mode == TargetMode.SPECIFIC_CONVERSATION:
            try:
                history = self.list_history(limit=200)
            except Exception as exc:
                return _done(
                    False,
                    error_code="CLI_HISTORY_ERROR",
                    detail=f"读取 {self.cli_label} 历史对话列表失败：{exc}",
                )
            matched, err_code, err_detail = match_cli_conversation(
                history,
                target_session_id=task.cli_session_id,
                target_title=task.conversation_title,
            )
            if matched is None:
                return _done(False, error_code=err_code, detail=err_detail)
            resolved_session = matched
            matched_conv_label = f"{matched.title[:40]} ({matched.session_id[:8]})"

        effective_cwd: Optional[str] = None
        if custom_cwd:
            effective_cwd = custom_cwd
        elif resolved_session is not None and resolved_session.cwd and Path(resolved_session.cwd).is_dir():
            effective_cwd = resolved_session.cwd

        argv, stdin_text = self.build_command(exe, task, resolved_session, effective_cwd)

        if dry_run:
            cmd_preview = " ".join(argv[:6]) + (" ..." if len(argv) > 6 else "")
            cwd_note = f"，目录: {effective_cwd}" if effective_cwd else ""
            return _done(
                True,
                detail=(
                    f"CLI 演练通过（未实际请求）：可执行文件 {Path(exe).name} → "
                    f"目标 {matched_conv_label}{cwd_note} → 命令 `{cmd_preview}`"
                ),
                matched_conv=matched_conv_label,
            )

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = self._run(
                argv,
                input=stdin_text,
                cwd=effective_cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
                creationflags=creation_flags,
            )
        except subprocess.TimeoutExpired:
            return _done(
                False,
                error_code="CLI_TIMEOUT",
                detail=f"{self.cli_label} 执行超时（超过 {self.timeout_seconds} 秒）",
                matched_conv=matched_conv_label,
            )
        except Exception as exc:
            return _done(
                False,
                error_code="CLI_EXEC_ERROR",
                detail=f"调用 {self.cli_label} 失败：{exc}",
                matched_conv=matched_conv_label,
            )

        stdout_clean = (proc.stdout or "").strip()
        stderr_clean = (proc.stderr or "").strip()

        if proc.returncode != 0:
            fallback = self.try_handle_nonzero_fallback(
                exe_path=exe,
                task=task,
                resolved_session=resolved_session,
                effective_cwd=effective_cwd,
                failed_proc=proc,
                matched_conv_label=matched_conv_label,
            )
            if fallback is not None:
                fb_ok, fb_code, fb_detail = fallback
                return _done(fb_ok, error_code=fb_code, detail=fb_detail, matched_conv=matched_conv_label)

            _, full_err = extract_cli_error_summary(stderr_clean, stdout_clean, proc.returncode)
            cmd_line = " ".join(argv[:6]) + (" ..." if len(argv) > 6 else "")
            detail = (
                f"{self.cli_label} 返回错误（退出码 {proc.returncode}）：{full_err}\n"
                f"\n[执行命令] {cmd_line}"
                + (f"\n[工作目录] {effective_cwd}" if effective_cwd else "")
            )
            return _done(
                False,
                error_code="CLI_EXIT_NONZERO",
                detail=detail,
                matched_conv=matched_conv_label,
            )

        reply_preview = " ".join(stdout_clean.splitlines())[:240]
        detail = f"已通过官方 {self.cli_label} 发送成功（目标：{matched_conv_label}）"
        if reply_preview:
            detail += f"\n\n[回复摘要]\n{_clip_tail(stdout_clean, 2500)}"
        return _done(True, detail=detail, matched_conv=matched_conv_label)


class AntigravityCLIRunner(BaseCLIRunner):
    """Official Antigravity CLI (`agy`) runner with conversation history support."""

    agent_type = AgentType.ANTIGRAVITY
    cli_label = "Antigravity CLI (agy)"
    supports_history = True

    def find_executable(self) -> Optional[str]:
        found = shutil.which("agy.exe") or shutil.which("agy")
        if found:
            return found
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidate = Path(local_app) / "agy" / "bin" / "agy.exe"
            if candidate.is_file():
                return str(candidate)
        return None

    def list_history(self, limit: int = 80) -> list[CLIConversationItem]:
        exe = self.find_executable()
        if not exe:
            return []
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = self._run(
            [exe, "conversations", "list", "--limit", "0", "--sort", "age"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=creation_flags,
        )
        if proc.returncode != 0:
            return []
        items = parse_agy_conversations_output(proc.stdout or "")
        return items[:limit] if limit > 0 else items

    def build_command(
        self,
        exe_path: str,
        task: ScheduledTask,
        resolved_session: Optional[CLIConversationItem],
        effective_cwd: Optional[str],
    ) -> tuple[list[str], Optional[str]]:
        argv = [exe_path]
        if resolved_session is not None:
            argv.extend(["--conversation", resolved_session.session_id])
        argv.extend(["--print", task.message])
        return argv, None


class CodexCLIRunner(BaseCLIRunner):
    """Official OpenAI Codex CLI (`codex`) runner with shared history and active-writer queue fallback."""

    agent_type = AgentType.CODEX
    cli_label = "Codex CLI (codex)"
    supports_history = True

    def __init__(
        self,
        codex_home: Optional[Path] = None,
        subprocess_runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        timeout_seconds: int = 3600,
    ) -> None:
        super().__init__(subprocess_runner=subprocess_runner, timeout_seconds=timeout_seconds)
        self._codex_home = codex_home

    def _get_codex_home(self) -> Path:
        if self._codex_home is not None:
            return self._codex_home
        env_home = os.environ.get("CODEX_HOME", "").strip()
        if env_home:
            return Path(env_home)
        return Path.home() / ".codex"

    @staticmethod
    def _resolve_native_codex_exe(npm_root: Path) -> Optional[str]:
        """Locate native codex.exe bundled inside `@openai/codex` to avoid cmd.exe quoting issues."""
        pkg_root = npm_root / "node_modules" / "@openai" / "codex"
        if not pkg_root.is_dir():
            return None
        for exe in pkg_root.rglob("codex.exe"):
            if exe.is_file():
                return str(exe)
        return None

    def find_executable(self) -> Optional[str]:
        # 1. Direct native codex.exe on PATH
        direct_exe = shutil.which("codex.exe")
        if direct_exe:
            return direct_exe

        # 2. Native codex.exe bundled under the npm directory hosting codex.cmd
        cmd_on_path = shutil.which("codex.cmd")
        if cmd_on_path:
            native = self._resolve_native_codex_exe(Path(cmd_on_path).resolve().parent)
            if native:
                return native

        appdata = os.environ.get("APPDATA", "")
        if appdata:
            npm_dir = Path(appdata) / "npm"
            native = self._resolve_native_codex_exe(npm_dir)
            if native:
                return native
            cmd_fallback = npm_dir / "codex.cmd"
            if cmd_fallback.is_file():
                return str(cmd_fallback)

        # 3. Fallback to codex.cmd / codex on PATH
        if cmd_on_path:
            return cmd_on_path
        generic = shutil.which("codex")
        if generic and not generic.lower().endswith(".ps1"):
            return generic
        return None

    def list_history(self, limit: int = 80) -> list[CLIConversationItem]:
        codex_home = self._get_codex_home()
        items = self._list_from_sqlite(codex_home, limit=limit)
        if items:
            return items
        return self._list_from_session_index(codex_home, limit=limit)

    @staticmethod
    def _list_from_sqlite(codex_home: Path, limit: int) -> list[CLIConversationItem]:
        candidates = sorted(
            codex_home.glob("state_*.sqlite"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for db_path in candidates:
            if not db_path.is_file():
                continue
            conn = None
            try:
                uri = f"file:{db_path.as_posix()}?mode=ro"
                conn = sqlite3.connect(uri, uri=True, timeout=3.0)
                conn.row_factory = sqlite3.Row
                cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
                if "id" not in cols:
                    continue
                name_expr = "name" if "name" in cols else "''"
                title_expr = "title" if "title" in cols else "''"
                cwd_expr = "cwd" if "cwd" in cols else "''"
                source_filter = (
                    "AND (source IS NULL OR source NOT LIKE '{\"subagent%')"
                    if "source" in cols
                    else ""
                )
                archived_filter = "AND archived = 0" if "archived" in cols else ""
                order_col = "updated_at" if "updated_at" in cols else "rowid"
                rows = conn.execute(
                    f"""
                    SELECT id, {name_expr} AS name, {title_expr} AS title,
                           {cwd_expr} AS cwd, {order_col} AS updated_at
                    FROM threads
                    WHERE 1=1 {archived_filter} {source_filter}
                    ORDER BY {order_col} DESC
                    LIMIT ?
                    """,
                    (max(1, limit),),
                ).fetchall()
                results: list[CLIConversationItem] = []
                for row in rows:
                    sid = (row["id"] or "").strip()
                    if not sid:
                        continue
                    raw_name = (row["name"] or "").strip()
                    raw_title = (row["title"] or "").strip()
                    display_title = raw_name or raw_title or "(无标题)"
                    display_title = " ".join(display_title.splitlines())
                    results.append(
                        CLIConversationItem(
                            session_id=sid,
                            title=display_title,
                            updated_at=_format_unix_ts(row["updated_at"]),
                            cwd=_clean_windows_path(row["cwd"] or ""),
                        )
                    )
                if results:
                    return results
            except Exception:
                continue
            finally:
                if conn is not None:
                    conn.close()
        return []

    @staticmethod
    def _list_from_session_index(codex_home: Path, limit: int) -> list[CLIConversationItem]:
        index_path = codex_home / "session_index.jsonl"
        if not index_path.is_file():
            return []
        by_id: dict[str, CLIConversationItem] = {}
        try:
            with index_path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    sid = str(obj.get("id", "")).strip()
                    name = str(obj.get("thread_name", "")).strip()
                    if not sid or name == "Guardian review":
                        continue
                    by_id[sid] = CLIConversationItem(
                        session_id=sid,
                        title=name or "(无标题)",
                        updated_at=_format_iso_ts(str(obj.get("updated_at", ""))),
                    )
        except Exception:
            return []
        items = list(by_id.values())
        items.sort(key=lambda x: x.updated_at, reverse=True)
        return items[:limit] if limit > 0 else items

    def build_command(
        self,
        exe_path: str,
        task: ScheduledTask,
        resolved_session: Optional[CLIConversationItem],
        effective_cwd: Optional[str],
    ) -> tuple[list[str], Optional[str]]:
        if resolved_session is not None:
            argv = [
                exe_path,
                "exec",
                "resume",
                "--skip-git-repo-check",
                resolved_session.session_id,
                "-",
            ]
            return argv, task.message

        argv = [exe_path, "exec", "--skip-git-repo-check"]
        if effective_cwd:
            argv.extend(["-C", effective_cwd])
        argv.append("-")
        return argv, task.message

    def try_handle_nonzero_fallback(
        self,
        exe_path: str,
        task: ScheduledTask,
        resolved_session: Optional[CLIConversationItem],
        effective_cwd: Optional[str],
        failed_proc: subprocess.CompletedProcess,
        matched_conv_label: str,
    ) -> Optional[tuple[bool, str, str]]:
        """When `codex exec resume` hits an active writer lock (e.g. open in Codex Desktop),
        automatically fall back to official `codex queue --thread <id> --message <msg> --resume`.
        """
        if resolved_session is None:
            return None
        combined = f"{failed_proc.stderr or ''}\n{failed_proc.stdout or ''}"
        if not _is_thread_writer_conflict(combined):
            return None

        queue_argv = [
            exe_path,
            "queue",
            "--thread",
            resolved_session.session_id,
            "--message",
            task.message,
            "--resume",
        ]
        if effective_cwd:
            queue_argv.extend(["-C", effective_cwd])

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            q_proc = self._run(
                queue_argv,
                cwd=effective_cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                creationflags=creation_flags,
            )
        except Exception as exc:
            return (
                False,
                "CLI_THREAD_LOCKED",
                (
                    f"目标 Codex 会话「{matched_conv_label}」正被 Codex 桌面端或其他进程占用（thread-store conflict），"
                    f"且自动改用官方 `codex queue` 投递时异常：{exc}\n\n"
                    f"[原始 exec resume 错误]\n{_clip_tail(combined, 2000)}"
                ),
            )

        q_out = (q_proc.stdout or "").strip()
        q_err = (q_proc.stderr or "").strip()
        if q_proc.returncode == 0:
            extra = "\n".join(part for part in (q_out, q_err) if part).strip()
            detail = (
                f"检测到目标会话「{matched_conv_label}」正由 Codex 桌面端/其他进程持有写入锁（thread-store conflict），"
                f"已自动改用官方 `codex queue` 将消息投递到该会话队列。"
            )
            if extra:
                detail += f"\n\n[codex queue 输出]\n{_clip_tail(extra, 2000)}"
            return True, "", detail

        _, q_full_err = extract_cli_error_summary(q_err, q_out, q_proc.returncode)
        return (
            False,
            "CLI_THREAD_LOCKED",
            (
                f"目标 Codex 会话「{matched_conv_label}」正被 Codex 桌面端或其他进程占用（thread-store conflict），"
                f"且自动改用官方 `codex queue` 也返回失败（退出码 {q_proc.returncode}）：{q_full_err}\n\n"
                "建议处理方式：\n"
                "  1. 若希望在 Codex 桌面端保持打开时定时发送，请改用「桌面 UI 模拟」模式；\n"
                "  2. 或在定时前先在 Codex 桌面端关闭/切换离开该线程，以释放写入锁。\n\n"
                f"[原始 exec resume 输出]\n{_clip_tail(combined, 2000)}"
            ),
        )


_CLI_RUNNERS: dict[AgentType, BaseCLIRunner] = {
    AgentType.ANTIGRAVITY: AntigravityCLIRunner(),
    AgentType.CODEX: CodexCLIRunner(),
}


def get_cli_runner(agent_type: AgentType) -> BaseCLIRunner:
    return _CLI_RUNNERS[agent_type]


def list_cli_runners() -> list[BaseCLIRunner]:
    return list(_CLI_RUNNERS.values())
