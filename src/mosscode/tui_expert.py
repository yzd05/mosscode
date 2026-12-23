"""An explicit, single-use consultation modal with payload-bounded cost preview and word-level Rich diffs."""

from __future__ import annotations

from dataclasses import replace

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static, TextArea

from .appearance import BRAND_COLOR, ERROR_COLOR, MUTED_COLOR, PARAMETER_COLOR, TOOL_SUCCESS_COLOR
from .context import estimate_text
from .expert import (
    INSTRUCTIONS,
    MAX_QUESTION_BYTES,
    Advice,
    AppliedPatch,
    Consultation,
    advice_handoff,
    applied_handoff,
    apply_patch,
    ask_expert,
    build_failure_draft,
    expand_draft_mentions,
    prepare,
    rollback_patch,
    strip_patch_blocks,
    verify_patch,
)
from .messages import ProviderError
from .tool_core import ToolFailure
from .tui_views import preview_text
from .user_command import CommandRun


def _format_usd(amount: float) -> str:
    if amount < 0.01:
        return f"${amount:.6f}"
    return f"${amount:.4f}"


class ExpertScreen(ModalScreen[str | None]):
    DEFAULT_CSS = """
    ExpertScreen { align: center middle; }
    ExpertScreen:inline { height: 100%; }
    ExpertScreen > Vertical {
        width: 100%; max-width: 104; height: 100%; max-height: 38;
        border: round #5c636e; padding: 0 1; overflow-y: auto;
    }
    ExpertScreen #expert-diff-box {
        height: 2fr; min-height: 8; margin: 0; padding: 0 1;
        border: round #5c636e; overflow-y: auto;
    }
    ExpertScreen TextArea { height: 1fr; min-height: 5; margin: 0; }
    ExpertScreen #expert-verify { height: 1; border: none !important; padding: 0 1; margin: 0; }
    ExpertScreen Horizontal { height: 1; }
    ExpertScreen Button {
        height: 1 !important; min-height: 1 !important; min-width: 6;
        border: none !important; padding: 0 1; margin-right: 1;
    }
    """
    BINDINGS = [
        Binding("escape", "leave", priority=True),
        Binding("ctrl+g", "fill_draft", priority=True),
        Binding("ctrl+p", "preview", priority=True),
        Binding("ctrl+e", "edit", priority=True),
        Binding("ctrl+d", "toggle_detail", priority=True),
        Binding("ctrl+y", "send_once", priority=True),
        Binding("ctrl+a", "apply_patch", priority=True),
        Binding("ctrl+t", "verify_patch", priority=True),
        Binding("ctrl+z", "undo_patch", priority=True),
        Binding("ctrl+l", "use", priority=True),
    ]

    def __init__(self, conversation, target, *, initial: str = ""):
        super().__init__()
        self.conversation = conversation
        self.target = target
        self.initial = initial.strip()
        self.request: Consultation | None = None
        self.question_sent = ""
        self.advice: Advice | None = None
        self.applied: AppliedPatch | None = None
        self.verification: CommandRun | None = None
        self.applied_note = ""
        self.response = ""
        self.show_detail = False
        self.phase = "edit"

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(f"咨询专家 · {self.target.name} / {self.target.model}", id="expert-title", markup=False)
            yield Static(
                "仅填写愿意发送的问题和片段。不会自动附加对话历史、项目文件、环境变量或工具。",
                id="expert-info",
                markup=False,
            )
            with VerticalScroll(id="expert-diff-box"):
                yield Static("", id="expert-diff")
            yield TextArea(id="expert-body", tab_behavior="focus")
            yield Input(
                placeholder="可选本机复验命令（仅在本机运行，不随问题外发，如 pytest -q tests/test_x.py）",
                id="expert-verify",
            )
            yield Static("", id="expert-help", markup=False)
            with Horizontal():
                yield Button("取消", id="expert-close")
                yield Button("提取草稿", id="expert-draft")
                yield Button("修改", id="expert-edit")
                yield Button("预览", id="expert-preview", variant="primary")
                yield Button("仅发送一次", id="expert-send", variant="warning")
                yield Button("应用补丁", id="expert-apply", variant="warning")
                yield Button("运行复验", id="expert-test", variant="primary")
                yield Button("回滚补丁", id="expert-undo")
                yield Button("交给本机继续", id="expert-use", variant="primary")

    def on_mount(self) -> None:
        if self.initial:
            self.query_one(TextArea).load_text(self.initial)
            self.run_worker(self._expand_initial())
        self._show("edit", self._edit_hint())

    async def _expand_initial(self) -> None:
        draft = await expand_draft_mentions(self.initial, self.conversation.registry)
        if self.phase != "edit":
            return
        if draft.text != self.initial:
            self.query_one(TextArea).load_text(draft.text)
        if draft.notice:
            self._set_info(draft.notice)
        self.query_one("#expert-help", Static).update(Text(self._edit_hint(), style=MUTED_COLOR))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "fill_draft":
            return self.phase == "edit"
        if action == "apply_patch":
            return self.phase == "result" and self.advice is not None and self.advice.patch.ok
        if action in {"verify_patch", "undo_patch"}:
            return self.phase == "applied" and self.applied is not None
        if action == "toggle_detail":
            return self.phase == "preview" or (
                self.phase == "result" and self.advice is not None and self.advice.patch.ok
            )
        return True

    def _edit_hint(self) -> str:
        raw = self.query_one(TextArea).text
        used = len(raw.encode("utf-8"))
        if used == 0:
            return f"已填 0 / {MAX_QUESTION_BYTES:,} 字节 · Ctrl+G 提取报错草稿 · Ctrl+P 预览 · Esc 取消"
        if used > MAX_QUESTION_BYTES:
            over = used - MAX_QUESTION_BYTES
            return f"已超出上限 {over:,} 字节（{used:,} / {MAX_QUESTION_BYTES:,} 字节，请删减片段） · Esc 取消"
        tokens = estimate_text(raw)
        return f"已填 {used:,} / {MAX_QUESTION_BYTES:,} 字节（约 {tokens:,} Token） · Ctrl+G 展开@/草稿 · Ctrl+P 预览"

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if self.phase == "edit" and event.text_area.id == "expert-body":
            self.query_one("#expert-help", Static).update(Text(self._edit_hint(), style=MUTED_COLOR))

    def _title_for(self, phase: str) -> str:
        base = f"咨询专家 · {self.target.name} / {self.target.model}"
        if phase == "edit":
            return f"{base} · 编辑问题"
        if phase == "preview":
            return f"{base} · 发送前预览"
        if phase == "busy":
            return f"{base} · 处理中"
        if phase == "applied":
            return f"{base} · 补丁已应用"
        if phase == "result" and self.advice is not None:
            if self.advice.patch.ok:
                return f"{base} · 差异预演（未落盘）"
            if self.advice.patch.has_blocks:
                return f"{base} · 补丁未通过校验"
            return f"{base} · 外部建议"
        return base

    def _set_info(self, message: str, color: str | None = None) -> None:
        if color is None:
            if message.startswith("✓"):
                color = TOOL_SUCCESS_COLOR
            elif message.startswith(("✗", "应用补丁失败", "写入失败", "回滚未完成")) or "✗" in message:
                color = ERROR_COLOR
            elif message.startswith("目标："):
                color = PARAMETER_COLOR
            else:
                color = MUTED_COLOR
        self.query_one("#expert-info", Static).update(Text(message, style=color))

    def _show(self, phase: str, hint: str, *, focus_verify: bool = False) -> None:
        self.phase = phase
        patch_ok = self.advice is not None and self.advice.patch.ok
        show_diff = (phase == "result" and patch_ok) or (phase == "applied" and self.applied is not None)
        self.query_one("#expert-title", Static).update(Text(self._title_for(phase), style=f"bold {BRAND_COLOR}"))
        self.query_one("#expert-help", Static).update(Text(hint, style=MUTED_COLOR))
        self.query_one("#expert-diff-box", VerticalScroll).display = show_diff
        self.query_one("#expert-draft").display = phase == "edit"
        self.query_one("#expert-preview").display = phase == "edit"
        self.query_one("#expert-edit").display = phase == "preview"
        self.query_one("#expert-send").display = phase == "preview"
        self.query_one("#expert-apply").display = phase == "result" and patch_ok
        self.query_one("#expert-test").display = phase == "applied" and self.applied is not None
        self.query_one("#expert-undo").display = phase == "applied" and self.applied is not None
        self.query_one("#expert-use").display = phase in {"result", "applied"}
        verify_input = self.query_one("#expert-verify", Input)
        verify_input.display = show_diff
        verify_input.disabled = phase == "busy"
        close_label = "完成" if phase == "applied" else ("关闭" if phase in {"result", "error"} else "取消")
        self.query_one("#expert-close", Button).label = close_label
        body = self.query_one(TextArea)
        body.read_only = phase != "edit"
        if focus_verify and verify_input.display:
            verify_input.focus()
        elif phase == "preview":
            self.query_one("#expert-send", Button).focus()
        elif phase == "result" and patch_ok:
            self.query_one("#expert-apply", Button).focus()
        elif phase == "applied" and self.applied is not None:
            self.query_one("#expert-use", Button).focus()
        else:
            body.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "expert-close": self.action_leave,
            "expert-draft": self.action_fill_draft,
            "expert-preview": self.action_preview,
            "expert-edit": self.action_edit,
            "expert-send": self.action_send_once,
            "expert-apply": self.action_apply_patch,
            "expert-test": self.action_verify_patch,
            "expert-undo": self.action_undo_patch,
            "expert-use": self.action_use,
        }
        actions[event.button.id]()

    def action_fill_draft(self) -> None:
        if self.phase != "edit":
            return
        self.run_worker(self._fill_draft())

    async def _fill_draft(self) -> None:
        if self.phase != "edit":
            return
        area = self.query_one(TextArea)
        current = area.text.strip()
        if current and "@" in current:
            expanded = await expand_draft_mentions(current, self.conversation.registry)
            if self.phase != "edit":
                return
            if expanded.text != current or expanded.notice:
                area.load_text(expanded.text)
                if expanded.notice:
                    self._set_info(expanded.notice)
                self.query_one("#expert-help", Static).update(Text(self._edit_hint(), style=MUTED_COLOR))
                return
        draft = build_failure_draft(self.conversation)
        if self.phase != "edit":
            return
        if draft.text:
            merged = f"{current}\n\n{draft.text}" if current and current not in draft.text else draft.text
            area.load_text(merged)
        verify_input = self.query_one("#expert-verify", Input)
        if draft.verify_command and not verify_input.value.strip():
            verify_input.value = draft.verify_command
        if draft.notice:
            self._set_info(draft.notice)
        self.query_one("#expert-help", Static).update(Text(self._edit_hint(), style=MUTED_COLOR))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "expert-verify" and self.phase == "applied":
            event.stop()
            self.action_verify_patch()

    def action_leave(self) -> None:
        self.dismiss(None)

    def action_edit(self) -> None:
        if self.phase == "preview":
            self.request = None
            self.show_detail = False
            self._set_info("修改后须重新预览。")
            self._show("edit", self._edit_hint())

    def _render_preview_info(self) -> None:
        assert self.request is not None
        req = self.request
        detail_line = (
            f"系统提示：{INSTRUCTIONS}"
            if self.show_detail
            else "隔离边界：不带对话历史 · 不带项目文件 · 不开放工具 · 按 Ctrl+D 查看固定系统提示"
        )
        self._set_info(
            f"目标：{req.target.base_url}（{req.target.protocol}） · 单次发送，禁重试与重定向\n"
            f"载荷：{req.question_bytes:,} / {MAX_QUESTION_BYTES:,} 字节"
            f"（约 {req.estimated_input_tokens:,} 输入 Token · 输出上限 {req.target.max_output_tokens:,} Token）\n"
            f"预估费用：常见约 {_format_usd(req.typical_cost)}，本次载荷封顶 ≤ {_format_usd(req.ceiling)}（非服务商账单硬限）\n"
            f"{detail_line}"
        )

    def action_preview(self) -> None:
        if self.phase != "edit":
            return
        try:
            request = prepare(self.target, self.query_one(TextArea).text)
        except ValueError as exc:
            self.query_one("#expert-help", Static).update(str(exc))
            return
        self.request = request
        self.show_detail = False
        self._render_preview_info()
        self._show("preview", "Ctrl+Y 仅发送一次 · Ctrl+E 返回修改 · Ctrl+D 系统提示 · Esc 取消")

    def action_toggle_detail(self) -> None:
        if self.phase == "preview" and self.request is not None:
            self.show_detail = not self.show_detail
            self._render_preview_info()
            return
        if self.phase == "result" and self.advice is not None and self.advice.patch.ok:
            self.show_detail = not self.show_detail
            self._render_result_view()

    def action_send_once(self) -> None:
        if self.phase != "preview" or self.request is None:
            return
        request, self.request = self.request, None
        self.question_sent = request.question
        self.show_detail = False
        self._show("busy", "等待专家回复… Esc 中止等待，已发送请求仍可能计费。")
        self.run_worker(self._send(request))

    @staticmethod
    def _files_badge(changes) -> str:
        return "、".join(f"{item.display} (+{item.added} -{item.removed})" for item in changes)

    def _render_result_view(self, status_prefix: str = "") -> None:
        assert self.advice is not None
        advice = self.advice
        cost = "费用未知，已暂停咨询" if advice.cost is None else f"实测约 {_format_usd(advice.cost)}"
        prefix = f"{status_prefix} · " if status_prefix else ""
        if advice.patch.ok:
            files = self._files_badge(advice.patch.changes)
            self._set_info(f"{prefix}{cost} · 本机校验通过（{files}），尚未写入磁盘。")
            self.query_one("#expert-diff", Static).update(preview_text(advice.patch.diff))
            prose = strip_patch_blocks(advice.text)
            body_text = (
                advice.text
                if self.show_detail
                else (prose or "（专家仅返回结构化补丁，无额外说明；按 Ctrl+D 查看原始全文）")
            )
            self.query_one(TextArea).load_text(body_text)
            toggle_label = "切换精简说明" if self.show_detail else "查看原始全文"
            self._show("result", f"Ctrl+A 应用补丁 · Ctrl+D {toggle_label} · Ctrl+L 仅转交文字 · Esc 关闭")
            return
        if advice.patch.has_blocks:
            self._set_info(f"{prefix}{cost} · ✗ 补丁未通过本机校验（{advice.patch.code}）：{advice.patch.reason}")
            self.query_one(TextArea).load_text(advice.text)
            self._show("result", "补丁不可直接应用 · Ctrl+L 仅转交文字核实 · Esc 关闭并丢弃")
            return
        self._set_info(f"{prefix}{cost} · 以下是外部建议，尚未执行。")
        self.query_one(TextArea).load_text(advice.text)
        self._show("result", "Ctrl+L 将问题和建议加入本机会话并继续 · Esc 关闭并丢弃")

    async def _send(self, request: Consultation) -> None:
        try:
            advice = await ask_expert(self.conversation, request)
        except ProviderError as exc:
            note = " 用量未知，已暂停咨询。" if self.conversation.expert_cost_unknown else ""
            self._show("error", f"{exc}{note} Esc 关闭")
            return
        self.advice = advice
        self.response = advice_handoff(request.question, advice.text)
        self._render_result_view()

    def action_apply_patch(self) -> None:
        if self.phase != "result" or self.advice is None or not self.advice.patch.ok:
            return
        self._show("busy", "正在核对文件快照并原子写入补丁…")
        self.run_worker(self._apply())

    async def _apply(self) -> None:
        assert self.advice is not None
        try:
            applied = await apply_patch(self.conversation.registry, self.advice.patch)
        except ToolFailure as exc:
            if exc.details.get("dirty_files") or exc.code == "partial_write_unrecovered":
                self.applied_note = str(exc)
                self._set_info(f"应用补丁失败：{exc}")
                self._show("error", "请检查冲突或未恢复的文件 · Esc 关闭")
                return
            self._set_info(f"应用补丁失败：{exc}")
            self._show("result", "Ctrl+L 仅转交文字 · Esc 关闭")
            return
        except OSError as exc:
            self._set_info(f"写入失败：{exc.strerror or exc}（已回滚部分修改）")
            self._show("result", "Ctrl+L 仅转交文字 · Esc 关闭")
            return
        self.applied = applied
        self.verification = None
        files_plain = "、".join(item.display for item in applied.changes)
        files_stats = self._files_badge(applied.changes)
        self.applied_note = f"已在本机应用专家结构化补丁：{files_plain}。"
        self._set_info(f"✓ 已写入磁盘（{files_stats}） · 下方保留专家验证提示。")
        self.query_one("#expert-diff", Static).update(preview_text(applied.diff))
        prose = strip_patch_blocks(self.advice.text)
        self.query_one(TextArea).load_text(prose or "（可在下方输入本机测试命令按 Ctrl+T 独立复验，或按 Ctrl+Z 回滚）")
        self._show("applied", "Ctrl+T 运行复验 · Ctrl+Z 回滚补丁 · Ctrl+L 交给本机继续 · Esc 完成关闭")

    def action_verify_patch(self) -> None:
        if self.phase != "applied" or self.applied is None:
            return
        command = self.query_one("#expert-verify", Input).value.strip()
        if not command:
            self._show(
                "applied",
                "请先填写本机复验命令后按 Enter 或 Ctrl+T · Ctrl+Z 回滚补丁 · Esc 完成关闭",
                focus_verify=True,
            )
            return
        self._show("busy", f"正在运行本机独立复验：{command}")
        self.run_worker(self._verify(command))

    async def _verify(self, command: str) -> None:
        assert self.applied is not None
        run = await verify_patch(command, self.conversation.registry)
        self.verification = run
        files_plain = "、".join(item.display for item in self.applied.changes)
        files_stats = self._files_badge(self.applied.changes)
        if run.problem:
            info = f"复验未执行：{run.problem} · 可按 Ctrl+Z 回滚"
            self.applied_note = f"已在本机应用专家结构化补丁：{files_plain}（复验未执行：{run.problem}）。"
        elif run.exit_code == 0:
            info = f"✓ 本机复验通过（退出码 0，{run.elapsed:.2f}s） · {files_stats}"
            self.applied_note = f"已在本机应用专家结构化补丁并通过复验（{run.command}）：{files_plain}。"
        else:
            info = f"✗ 本机复验未通过（退出码 {run.exit_code}，{run.elapsed:.2f}s） · 建议按 Ctrl+Z 回滚"
            self.applied_note = f"已在本机应用专家结构化补丁，但复验未通过（退出码 {run.exit_code}）：{files_plain}。"
        self._set_info(info)
        output = run.output or run.problem or "（无输出）"
        self.query_one(TextArea).load_text(f"【本机独立复验结果】\n$ {run.command}\n{output}")
        self._show("applied", "Ctrl+T 重新复验 · Ctrl+Z 回滚补丁 · Ctrl+L 交给本机继续 · Esc 完成关闭")

    def action_undo_patch(self) -> None:
        if self.phase != "applied" or self.applied is None:
            return
        self._show("busy", "正在回滚补丁并恢复修改前文件…")
        self.run_worker(self._undo())

    async def _undo(self) -> None:
        assert self.applied is not None
        try:
            restored = await rollback_patch(self.conversation.registry, self.applied)
        except (ToolFailure, OSError) as exc:
            self._set_info(f"回滚未完成：{exc}")
            if isinstance(exc, ToolFailure) and (
                exc.details.get("dirty_files") or exc.code == "partial_rollback_unrecovered"
            ):
                self.applied_note = str(exc)
                self.verification = None
                self._show("error", "请检查冲突或未恢复的文件 · Esc 关闭")
                return
            self._show("applied", "Ctrl+T 运行复验 · Ctrl+L 交给本机继续 · Esc 关闭")
            return
        if self.advice is not None and restored is not None:
            self.advice = replace(self.advice, patch=restored)
        self.applied = None
        self.verification = None
        self.applied_note = ""
        self._render_result_view("已回滚补丁，文件已恢复原状")

    def action_use(self) -> None:
        if self.phase == "result":
            self.dismiss(self.response)
            return
        if self.phase == "applied" and self.applied is not None:
            self.dismiss(applied_handoff(self.question_sent, self.applied.diff, self.verification))
