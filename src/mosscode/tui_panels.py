"""Local command execution, shell/compact/resume flows, CommandUI, and approval/question panels."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
from dataclasses import replace

from rich.text import Text
from textual.containers import VerticalScroll
from textual.css.query import NoMatches
from textual.widgets import Input, OptionList, Static

from .appearance import MUTED_COLOR, OPERATION_COLOR, PARAMETER_COLOR, compact_notice, startup_banner
from .builtin_commands import dispatch
from .commands import CommandContext, Parsed, parse_input, unknown_note
from .config import ConfigError, ProviderConfig, provider_display_name, refreshed
from .conversation import Notice, Resumed
from .credentials import protect_providers
from .follow import SOURCES as FOLLOWED
from .messages import IMAGE_MARK, CompactFailed, CompactFinished, CompactStarted, Message, ProviderError
from .permissions import Answer, ApprovalRequest, QuestionRequest, safe_display
from .redaction import is_loopback_url, redact
from .runtime_factory import with_model
from .scrollback import redraw_transcript
from .tools import shell_label
from .tools.ask import OTHER as OTHER_ANSWER
from .tui_expert import ExpertScreen
from .tui_model_picker import DEFAULT_PANEL_HELP
from .tui_views import (
    CANCELLED_COMPACT,
    ChatEntry,
    CompactRow,
    PromptArea,
    ShellRow,
    _writes_only,
    choice_label,
    choice_prompt,
    preview_text,
    resumed_rows,
    rewound_image,
    shell_name,
)


class _CommandUIMixin:
    """Command dispatch, local shell/compact/resume, CommandUI, and interactive panels mixed into MossCodeApp."""

    async def _start_shell(self, command: str, *, keep: bool) -> None:
        chat = self.query_one("#chat", VerticalScroll)
        self._shell_row = ShellRow(command, keep)
        await chat.mount(self._shell_row)
        chat.anchor()
        self._generating = True
        self._tick()
        self._reply_task = asyncio.create_task(self._run_shell(command, keep))

    async def _run_shell(self, command: str, keep: bool) -> None:
        row = self._shell_row
        try:
            row.finish(await self.conversation.run_command(command, keep=keep))
        except asyncio.CancelledError:
            if not self._closing:
                row.stop("已取消 · 未加入对话")
        except ProviderError as exc:
            row.stop(f"未执行 · {exc}")
        finally:
            self._generating = False
            self._shell_row = None
            if not self._closing:
                await self._commit_ready_transcript()
                field = self.query_one("#prompt", PromptArea)
                queued = self.conversation.take_queued()
                if queued:
                    field.value = "\n\n".join((*queued, field.value) if field.value.strip() else queued)
                self._refresh_queue()
                self._refresh_context()
                self._status("")

    @staticmethod
    def _note(text: str | Text, style: str | None = None) -> Static:
        rendered = text.copy() if isinstance(text, Text) else Text(text, style=style or "")
        note = Static(rendered, classes="local-note")
        note.transcript = rendered.copy()
        return note

    async def _local_note(self, text: str | Text, style: str | None = None) -> None:
        if self._closing or self._exit:
            return
        try:
            chat = self.query_one("#chat", VerticalScroll)
        except NoMatches:
            return
        if not chat.is_attached:
            return
        await chat.mount(self._note(text, style))
        chat.anchor()
        await self._commit_ready_transcript()

    @staticmethod
    def _compact_style(event) -> str | None:
        return OPERATION_COLOR if isinstance(event, CompactFailed) and event.code != "nothing" else None

    async def _show_compact(self, manual: bool, before=None) -> None:
        chat = self.query_one("#chat", VerticalScroll)
        self._compact_row = CompactRow(manual)
        self._compacting = self._compact_row.started
        await chat.mount(self._compact_row, before=before)
        chat.anchor()
        self._tick()

    async def _end_compact(self, text: str, style: str | None = None, before=None) -> None:
        """The running row becomes the result; without one (nothing to compact) a note is added."""
        self._compacting = None
        row, self._compact_row = self._compact_row, None
        if row is not None:
            row.finish(text, style)
            return
        chat = self.query_one("#chat", VerticalScroll)
        await chat.mount(self._note(text, style), before=before)
        chat.anchor()

    async def _start_compact(self, instructions: str) -> None:
        self.started = self._compacting = self._now()
        self._generating = True
        self._tick()
        self._reply_task = asyncio.create_task(self._run_compact(instructions))

    async def _run_compact(self, instructions: str) -> None:
        try:
            async with aclosing(self.conversation.compact(instructions)) as stream:
                async for event in stream:
                    if isinstance(event, CompactStarted):
                        await self._show_compact(event.manual)
                    elif isinstance(event, (CompactFinished, CompactFailed)):
                        await self._end_compact(compact_notice(event), self._compact_style(event))
                    elif isinstance(event, Notice):
                        await self._local_note("! " + event.text, OPERATION_COLOR)
                    await self._commit_ready_transcript()
        except asyncio.CancelledError:
            if not self._closing:
                await self._end_compact(CANCELLED_COMPACT)
        except ProviderError as exc:
            await self._end_compact(f"! {exc}", OPERATION_COLOR)
        finally:
            self._generating = False
            self._compacting = None
            if not self._closing:
                await self._commit_ready_transcript()
                field = self.query_one("#prompt", PromptArea)
                queued = self.conversation.take_queued()
                if queued:
                    field.value = "\n\n".join((*queued, field.value) if field.value.strip() else queued)
                self._refresh_queue()
                self._refresh_context()
                self._status("")

    async def _clear_screen(self) -> None:
        """Like Claude Code's /clear: wipe the screen and scrollback, then start again from the banner."""
        self._recent_tools.clear()
        self._last_turn_entries.clear()
        if not self.is_inline:
            return
        async with self._scrollback_lock:
            self._history = [startup_banner(self._banner_label())]
            self._banner_provider = self.provider_name
            self._banner_model = self.model or (
                self._installed_provider_config.model
                if getattr(self, "_installed_provider_config", None) is not None
                else ""
            )
            with self.batch_update():
                redraw_transcript(self, self._history)

    def _start_resume(self, session_id: str, *, startup: bool = False) -> None:
        self.started = self._now()
        self._generating = True
        self._stage("恢复会话中…")
        self._reply_task = asyncio.create_task(self._run_resume(session_id, startup))

    async def _show_resumed(self, event: Resumed) -> None:
        restored = event.restored
        self._usage = self.conversation.total_usage
        await self._clear_screen()
        when = restored.last_time.strftime("%Y-%m-%d %H:%M") if restored.last_time else "未知"
        await self._local_note(f"└ 已恢复会话 · {restored.title} · {event.messages} 条消息 · 上次活动 {when}")
        await self._show_history(restored.history)
        for notice in event.notices:
            await self._local_note("└ " + notice)

    async def _show_history(self, history) -> None:
        chat = self.query_one("#chat", VerticalScroll)
        for renderable in resumed_rows(history, shell_label(self.conversation.registry)):
            row = Static(renderable, classes="resumed-entry")
            row.transcript = renderable
            await chat.mount(row)
        chat.anchor()

    async def _run_resume(self, session_id: str, startup: bool = False) -> None:
        unanswered: tuple[str, ...] = ()
        try:
            if startup:
                await self._confirm_hooks()
            async with aclosing(self.conversation.resume(session_id)) as stream:
                async for event in stream:
                    if isinstance(event, Resumed):
                        unanswered = event.restored.unanswered
                        await self._show_resumed(event)
                    elif isinstance(event, CompactStarted):
                        await self._show_compact(event.manual)
                    elif isinstance(event, (CompactFinished, CompactFailed)):
                        await self._end_compact(compact_notice(event), self._compact_style(event))
                    elif isinstance(event, Notice):
                        await self._local_note("! " + event.text, OPERATION_COLOR)
                    await self._commit_ready_transcript()
        except asyncio.CancelledError:
            if not self._closing and self._compact_row is not None:
                await self._end_compact(CANCELLED_COMPACT)
        except ProviderError as exc:
            if not self._closing and self._compact_row is not None:
                await self._end_compact(f"! {exc}", OPERATION_COLOR)
            else:
                await self._local_note(f"! {exc}", OPERATION_COLOR)
        finally:
            self._generating = False
            self._compacting = None
            if not self._closing:
                await self._commit_ready_transcript()
                field = self.query_one("#prompt", PromptArea)
                texts = [*unanswered, *self.conversation.take_queued()]
                if texts:
                    field.value = "\n\n".join((*texts, field.value) if field.value.strip() else texts)
                self._refresh_queue()
                self._refresh_context()
                self._status("")
                if startup:
                    self._resume = None
                    self._startup_task = asyncio.create_task(self._initialize())

    def _show_panel(self, title: str, rows: int) -> None:
        self._panel_rows = rows
        self.query_one("#model-title", Static).update(title)
        options = self.query_one("#models", OptionList)
        options.styles.height = min(8, rows)
        self.query_one("#model-panel").display = True
        self._place_prompt()
        options.focus()
        self.call_later(self._fit_chat)

    async def _command(self, typed: str, parsed: Parsed) -> None:
        """Echo what was typed, then run it; prompt commands echo the command, not the template."""
        chat = self.query_one("#chat", VerticalScroll)
        await chat.mount(ChatEntry("You", typed))
        chat.anchor()
        await self._commit_ready_transcript()
        if parsed.kind == "unknown":
            await self._local_note(unknown_note(parsed, self.commands))
            return
        try:
            await dispatch(self._command_context(), parsed)
        except ProviderError as exc:
            await self._local_note(f"! {exc}", OPERATION_COLOR)

    def _command_context(self) -> CommandContext:
        return CommandContext(self.conversation, self, self.commands, self.settings)

    async def open_expert(self, initial: str = "") -> None:
        local = self.conversation.provider_config
        if not local or not is_loopback_url(local.base_url):
            await self.note("请先用 /model 切换到本机回环地址的模型，再使用 /expert。")
            return
        if self.settings is None or self.settings.sandbox.network == "none":
            await self.note("当前配置不允许专家咨询，未发送。")
            return
        if self.conversation.expert_cost_unknown:
            await self.note("上一次咨询费用未知，已暂停咨询。请先核实费用与服务用量。")
            return
        targets = [item for item in self.settings.providers if item.name != local.name]
        if not targets:
            await self.note("请先用 /connect 添加另一个提供商，再用 /model 切回本机模型。")
            return

        screen_holder: list[ExpertScreen] = []

        async def done(prompt):
            self.refresh_status()
            if prompt and self.conversation.provider_config is local and not self._task_running:
                await self._start_request(prompt, show_user=False, command="/expert", synthetic="expert")
            elif prompt:
                await self.note("会话或模型已变化，未转交专家建议。")
            elif screen_holder and screen_holder[0].applied_note:
                await self.note(screen_holder[0].applied_note)
            if self.conversation.notifications:
                self._schedule_notify()

        async def pick(index):
            if self._task_running or self.conversation.provider_config is not local:
                await self.note("当前会话已变化，请重新执行 /expert。")
                return
            screen = ExpertScreen(self.conversation, targets[index], initial=initial)
            screen_holder[:] = [screen]
            self.push_screen(screen, done)

        options = [Text(safe_display(redact(f"{item.name} · {item.model}"))) for item in targets]
        self.choose("选择专家 · 保持本机模型不变", options, 0, pick)

    async def note(self, text: str, style: str | None = None) -> None:
        await self._local_note(text, style)

    async def submit(
        self,
        prompt: str,
        *,
        command: str | None = None,
        fork=None,
        synthetic: str | None = None,
        images: dict | None = None,
    ) -> None:
        if synthetic is not None and self._task_running:
            return
        await self._start_request(
            prompt, show_user=False, command=command, fork=fork, images=images, synthetic=synthetic
        )

    def refresh_status(self) -> None:
        self._usage = self.conversation.total_usage
        self._refresh_context()
        self._status("")

    async def clear_screen(self) -> None:
        await self._clear_screen()

    def choose(self, title: str, options, current: int, on_pick, on_cancel=None) -> None:
        self._model_picker_active = False
        self._model_picker_choices = []
        self._model_picker_filtered = []
        if self.query("#model-filter"):
            search = self.query_one("#model-filter", Input)
            search.display = False
            search.value = ""
        if self.query("#model-effort"):
            self.query_one("#model-effort", Static).display = False
        self.query_one("#model-help", Static).update(DEFAULT_PANEL_HELP)
        picker = self.query_one("#models", OptionList)
        picker.clear_options()
        picker.add_options(list(options))
        self._pick, self._on_cancel = on_pick, on_cancel
        self._show_panel(title, len(options))
        picker.highlighted = current

    async def compact(self, instructions: str) -> None:
        await self._start_compact(instructions)

    def resume(self, session_id: str) -> None:
        self._start_resume(session_id)

    async def rewound(self, message: Message) -> None:
        await self._clear_screen()
        await self._show_history(self.conversation.history)
        images = {}
        for block in message.content:
            if block.kind == "image" and block.image is not None and IMAGE_MARK.fullmatch(block.image.alt):
                try:
                    images[block.image.alt] = rewound_image(block.image)
                except OSError:
                    continue
        if message.command is not None:
            images = {}
        self.query_one("#prompt", PromptArea).restore_message(message.shown, images)
        self._refresh_context()

    def _open_rewind(self) -> None:
        self.run_worker(dispatch(self._command_context(), parse_input("/rewind", self.commands)), group="rewind")

    async def switch_model(self, name: str, model: str | None = None) -> bool:
        async with self._model_switch_lock:
            return await self._switch_model_unlocked(name, model)

    async def _switch_model_unlocked(self, name: str, model: str | None = None) -> bool:
        if self.settings is None:
            await self._local_note(f"切换失败：未知 Provider：{name}。")
            return False
        config = next((item for item in self.settings.providers if item.name == name), None)
        if config is None:
            await self._local_note(f"切换失败：未知 Provider：{name}。")
            return False
        configured = next((item for item in self._configured_providers if item.name == name), config)
        installed = getattr(self, "_installed_provider_config", None) or self.conversation.provider_config
        if model is not None:
            base = configured
            try:
                if base.follow:
                    base = refreshed(base)
                    protect_providers((base,), include_keyring=False)
                config = with_model(base, model)
            except ConfigError as exc:
                await self._local_note(f"切换失败：{exc}")
                return False
            current_model = self.model or (
                self.conversation.provider_config.model if self.conversation.provider_config is not None else ""
            )
            same_runtime = installed is None or installed == config
            if config.name == self.provider_name and config.model == current_model and same_runtime:
                await self._local_note(f"└ 已在使用 {provider_display_name(config)} · {config.model}。")
                return True
            if await self._switch_model(config, force=True):
                providers = tuple(config if item.name == name else item for item in self.settings.providers)
                self.settings = replace(self.settings, providers=providers)
                self.conversation.provider_configs = providers
                return True
            return False
        if not configured.follow:
            same_model = not self.model or configured.model == self.model
            same_runtime = installed is None or installed == configured
            if configured.name == self.provider_name and same_model and configured is config and same_runtime:
                await self._local_note(f"└ 已在使用 {provider_display_name(configured)} · {configured.model}。")
                return True
            if await self._switch_model(configured, force=(configured is not config or not same_runtime)):
                if configured is not config:
                    providers = tuple(configured if item.name == name else item for item in self.settings.providers)
                    self.settings = replace(self.settings, providers=providers)
                    self.conversation.provider_configs = providers
                return True
            return False
        try:
            config = refreshed(configured)
        except ConfigError as exc:
            await self._local_note(f"切换失败：{exc}")
            return False
        protect_providers((config,), include_keyring=False)
        if await self._switch_model(config, again=config.name == self.provider_name):
            providers = tuple(config if item.name == name else item for item in self.settings.providers)
            self.settings = replace(self.settings, providers=providers)
            self.conversation.provider_configs = providers
            self._configured_providers = tuple(
                config if item.name == name else item for item in self._configured_providers
            )
            return True
        return False

    async def _refresh_banner_display(self) -> None:
        """Keep the top startup banner synchronized with the active provider/model."""
        import os

        banner_renderable = startup_banner(self._banner_label())
        active_model = self.model or (
            self._installed_provider_config.model
            if getattr(self, "_installed_provider_config", None) is not None
            else ""
        )
        if self.query("#banner"):
            self.query_one("#banner", Static).update(banner_renderable)
            self._banner_provider = self.provider_name
            self._banner_model = active_model
            return
        if self.is_inline and self._history and not self._closing:
            async with self._scrollback_lock:
                if self._history:
                    self._history[0] = banner_renderable
                    if os.environ.get("TERMINAL_EMULATOR") != "JetBrains-JediTerm":
                        self._banner_provider = self.provider_name
                        self._banner_model = active_model
                        with self.batch_update():
                            redraw_transcript(self, self._history)

    async def _switch_model(self, config: ProviderConfig, *, again: bool = False, force: bool = False) -> bool:
        """again: the current provider, read again from the tool it follows."""
        prev_provider, prev_model = self.provider_name, self.model
        same_model = not prev_model or config.model == prev_model
        if config.name == prev_provider and same_model and not again and not force:
            await self._local_note(f"└ 已在使用 {provider_display_name(config)} · {config.model}。")
            return False
        protect_providers((config,), include_keyring=False)
        provider = None
        close_error: Exception | None = None
        try:
            provider = self.provider_factory(config)
            await self.conversation.set_provider(
                provider, config.budget(), (config.name, config.protocol, config.model)
            )
        except (ProviderError, ConfigError) as exc:
            if provider is None or self.conversation.provider is not provider:
                await self._local_note(f"切换失败：{exc}")
                return False
            close_error = exc
        except OSError as exc:
            if provider is None or self.conversation.provider is not provider:
                raise
            close_error = exc
        self._installed_provider_config = config
        self.provider_name, self.model = config.name, config.model
        self._usage = self.conversation.total_usage
        self._record_recent_model(config.name, config.model)
        self._refresh_context()
        disp = provider_display_name(config)
        had_history = bool(self.conversation.history)
        model_changed = config.name != prev_provider or (bool(prev_model) and config.model != prev_model)
        history_clause = "；对话历史保留。" if had_history else "。"
        if again:
            headline = f"└ 已重新读取 {FOLLOWED[config.follow]} 的设置：{disp} · {config.model}{history_clause}"
        else:
            headline = f"└ 已切换到 {disp} · {config.model}{history_clause}"
        if not again or model_changed:
            note_text = Text(headline)
            hint = (
                "\n  提示：中途切换模型会丢失前序思考与缓存，可能影响发挥；新话题建议 /clear。"
                if had_history
                else "\n  提示：对话中途切换模型可能影响上下文衔接与发挥；换新话题建议先 /clear。"
            )
            note_text.append(hint, style=MUTED_COLOR)
            await self._local_note(note_text)
        else:
            await self._local_note(headline)
        if close_error is not None:
            await self._local_note(f"! 旧模型连接关闭失败：{close_error}", OPERATION_COLOR)
        if note := config.window_note():
            await self._local_note(f"└ {note}")
        if (problem := self.conversation.thinking_problem()) is not None:
            await self._local_note(
                f"└ 思考强度 {self.conversation.thinking}：{disp} 不支持（{problem}），这个模型的请求按配置发送。"
            )
        await self._refresh_banner_display()
        self._status("")
        return True

    def _close_model_panel(self) -> None:
        self._pick = self._on_cancel = None
        self._model_picker_active = False
        self._model_picker_choices = []
        self._model_picker_filtered = []
        if self.query("#model-filter"):
            search = self.query_one("#model-filter", Input)
            search.display = False
            search.value = ""
        if self.query("#model-effort"):
            self.query_one("#model-effort", Static).display = False
        self.query_one("#model-panel").display = False
        self._place_prompt()
        if not self._approval_request and not self._question:
            self._focus_home()
        self.call_later(self._fit_chat)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "model-filter" and getattr(self, "_model_picker_active", False):
            self._render_model_picker(event.value)

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "model-filter" and getattr(self, "_model_picker_active", False):
            choice = self._current_picker_choice()
            if choice is not None:
                await self._apply_model_choice(choice, persist_default=True, silent_persist=True)
        elif event.input.id == "connect-input":
            await self._handle_connect_input(event.value)

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "models" and getattr(self, "_model_picker_active", False):
            self._render_model_effort()

    async def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "models":
            if getattr(self, "_model_picker_active", False):
                choice = self._current_picker_choice()
                if choice is not None:
                    await self._apply_model_choice(choice, persist_default=True, silent_persist=True)
                return
            pick = self._pick
            self._close_model_panel()
            if pick is not None:
                await pick(event.option_index)
        elif event.option_list.id == "connect-options":
            await self._handle_connect_option(event.option_index)
        elif event.option_list.id == "approval-options" and self._approval_request:
            self._answer_approval(self._approval_request.choices[event.option_index])
        elif event.option_list.id == "question-options" and self._question is not None:
            self._pick_question(event.option_index)

    def _waiting(self, request: ApprovalRequest) -> bool:
        registry = self.conversation.registry
        future = registry.permissions.pending.get(request.id) if registry is not None else None
        return future is not None and not future.done()

    def _member_approval(self, request: ApprovalRequest) -> None:
        """A background sub-agent's request; once the window is closing there is no card to show, so it is refused."""
        if self._closing or not self.query("#approval-panel"):
            if self.conversation.registry is not None:
                self.conversation.registry.permissions.respond(request.id, "deny")
            return
        self._show_approval(request)

    def _show_approval(self, request: ApprovalRequest) -> None:
        if self._question is not None:
            if all(item.id != request.id for item in self._approval_queue):
                self._approval_queue.append(request)
            return
        if self._approval_request is not None and self._approval_request.id != request.id:
            if all(item.id != request.id for item in self._approval_queue):
                self._approval_queue.append(request)
                self._status(self._status_note)
            return
        self._approval_request = request
        operation = request.operation
        labels = {
            "read_file": "读取文件",
            "write_file": "写入文件",
            "edit_file": "修改文件",
            "glob": "查找文件",
            "grep": "搜索内容",
            "repo_map": "生成代码地图",
            "exit_plan_mode": "审阅计划",
            "execute_command": shell_name(shell_label(self.conversation.registry)),
        }
        text = Text()
        if operation.tool == "exit_plan_mode":
            text.append(
                "审阅方案" + (f" · {request.source}" if request.source else ""), style=f"bold {OPERATION_COLOR}"
            )
            if request.reason:
                text.append("\n" + request.reason, style=MUTED_COLOR)
        else:
            text.append(
                "需要授权 · "
                + ("沙箱中的命令联网" if operation.network else labels.get(operation.tool, operation.tool))
                + (" · 在沙箱外运行" if operation.unsandboxed else "")
                + (" · 沙箱只限制写入" if _writes_only(operation) else "")
                + (f" · {request.source}" if request.source else "")
                + "\n",
                style=f"bold {OPERATION_COLOR}",
            )
            text.append(safe_display(operation.target), style=PARAMETER_COLOR)
            if operation.cwd is not None:
                text.append("\n工作目录：" + operation.cwd)
            has_full_risk_preview = bool(
                operation.risk and operation.preview and operation.preview.startswith("高风险命令：")
            )
            if (
                request.reason
                and not has_full_risk_preview
                and not (operation.preview and request.reason == "需确认后执行")
            ):
                text.append("\n" + request.reason, style=MUTED_COLOR)
            if operation.preview:
                text.append("\n")
                text.append_text(preview_text(operation.preview))
        self._approval_text = text
        self.query_one("#approval-detail", Static).update(text)
        self.query_one("#approval-panel").display = True
        self._place_prompt()
        options = self.query_one("#approval-options", OptionList)
        options.clear_options()
        options.add_options(
            [choice_prompt(choice_label(request, choice), index=i + 1) for i, choice in enumerate(request.choices)]
        )
        options.styles.height = len(request.choices)
        options.highlighted = 0
        options.focus()
        if self.query("#approval-help"):
            self.query_one("#approval-help", Static).update(
                f"1–{len(request.choices)} 快捷选择 · ↑↓ 移动 · Enter 确认 · Esc 拒绝 · Ctrl+C 取消"
            )
        if not self._generating:
            self._status("等待确认 · Esc 拒绝")
        else:
            self._status(self._status_note)
        self._tick()
        self.call_later(self._fit_chat)

    def _show_question(self, request: QuestionRequest) -> None:
        if self._question is not None or self._closing or not self.query("#question-panel"):
            return
        if self._approval_request is not None:
            self._question_waiting = request
            return
        self._question, self._question_step, self._question_answers = request, 0, []
        self._question_checked, self._question_typing = set(), False
        self._render_question()

    def _question_labels(self) -> list[Text]:
        question = self._question.questions[self._question_step]
        labels = []
        for index, (label, description) in enumerate(question.options):
            if question.multi_select:
                mark = "[x] " if index in self._question_checked else "[ ] "
            else:
                mark = f"{index + 1}. "
            text = Text(mark + safe_display(label, 30))
            if description:
                text.append(" — " + safe_display(description, 200), style=MUTED_COLOR)
            labels.append(text)
        labels.append(Text(("    " if question.multi_select else f"{len(question.options) + 1}. ") + OTHER_ANSWER))
        return labels

    def _render_question(self, highlighted: int = 0) -> None:
        request = self._question
        question = request.questions[self._question_step]
        text = Text(question.header, style=f"bold {OPERATION_COLOR}")
        if len(request.questions) > 1:
            text.append(f" · 第 {self._question_step + 1}/{len(request.questions)} 题", style=f"bold {OPERATION_COLOR}")
        if question.multi_select:
            text.append(" · 可多选", style=f"bold {OPERATION_COLOR}")
        if request.source:
            text.append(f" · {request.source}")
        text.append("\n" + safe_display(question.question, 1000))
        self.query_one("#question-detail", Static).update(text)
        options = self.query_one("#question-options", OptionList)
        options.clear_options()
        options.add_options(self._question_labels())
        options.highlighted = highlighted
        self.query_one("#question-help", Static).update(
            "↑↓ 选择 · 空格勾选 · Enter 确认 · Esc 跳过"
            if question.multi_select
            else "↑↓ 选择 · Enter 确认 · Esc 跳过 · Ctrl+C 取消"
        )
        self.query_one("#question-panel").display = True
        self._place_prompt()
        options.focus()
        self._stage("等待回答 · Esc 不回答")
        self.call_later(self._fit_chat)

    def _toggle_question(self) -> None:
        if self._question is None or self._question_typing:
            return
        question = self._question.questions[self._question_step]
        index = self.query_one("#question-options", OptionList).highlighted
        if not question.multi_select or index is None or index >= len(question.options):
            return
        self._question_checked ^= {index}
        self._render_question(index)

    def _pick_question(self, index: int) -> None:
        question = self._question.questions[self._question_step]
        if index >= len(question.options):
            self._question_typing = True
            self._place_prompt()
            field = self.query_one("#prompt", PromptArea)
            self._question_draft, field.value = field.value, ""
            self.query_one("#question-help", Static).update("在输入框中输入你的回答 · Enter 提交 · Esc 返回选项")
            field.focus()
            self._stage("等待回答 · 输入回答后 Enter 提交 · Esc 返回选项")
            return
        picked = sorted(self._question_checked) if question.multi_select and self._question_checked else [index]
        self._next_question(Answer(tuple(question.options[i][0] for i in picked)))

    def _next_question(self, answer: Answer) -> None:
        if self._question_typing:
            self._question_typing = False
            self.query_one("#prompt", PromptArea).value = self._question_draft
        self._question_answers.append(answer)
        self._question_checked = set()
        if len(self._question_answers) < len(self._question.questions):
            self._question_step += 1
            self._render_question()
            return
        self._finish_question()

    def _finish_question(self) -> None:
        """Send the answers given so far; the remaining questions go unanswered."""
        request = self._question
        if request is None:
            return
        answers = tuple(self._question_answers)
        answers += (None,) * (len(request.questions) - len(answers))
        if self.conversation.registry is not None:
            self.conversation.registry.permissions.answer(request.id, answers)
        self._hide_question()

    def _hide_question(self) -> None:
        if self._question is None:
            return
        if self._question_typing and not self._closing:
            self.query_one("#prompt", PromptArea).value = self._question_draft
        self._question, self._question_answers, self._question_checked = None, [], set()
        self._question_step, self._question_typing, self._question_draft = 0, False, ""
        if self._closing:
            return
        self.query_one("#question-panel").display = False
        self._place_prompt()
        if self._approval_queue:
            self._hide_approval()
        else:
            self._focus_home()
        self._status(self._status_note if self._generating else "")
        self._tick()
        self.call_later(self._fit_chat)

    def _hide_approval(self) -> None:
        """The next request still waiting stays or comes up."""
        waiting = [
            item
            for item in ([self._approval_request] if self._approval_request else []) + self._approval_queue
            if self._waiting(item)
        ]
        self._approval_request = None
        self._approval_queue = waiting[1:]
        if waiting and not self._closing:
            self._show_approval(waiting[0])
            return
        self.query_one("#approval-panel").display = False
        self._place_prompt()
        question, self._question_waiting = self._question_waiting, None
        if question is not None and self._waiting(question) and not self._closing:
            self._show_question(question)
            return
        if not self._closing:
            self._focus_home()
        self.call_later(self._fit_chat)

    def _withdraw_approval(self, request_id: str) -> None:
        """A background sub-agent's request answered elsewhere or cancelled."""
        if self._closing:
            return
        self._approval_queue = [item for item in self._approval_queue if item.id != request_id]
        if not self.query("#approval-panel"):
            if self._approval_request is not None and self._approval_request.id == request_id:
                self._approval_request = None
            return
        if self._approval_request is not None and self._approval_request.id == request_id:
            self._approval_request = None
            self._hide_approval()
            if self._approval_request is None and not self._generating:
                self._status("")
        else:
            self._status(self._status_note)

    def _answer_approval(self, choice: str) -> None:
        if self._approval_request and self.conversation.registry:
            request, self._approval_request = self._approval_request, None
            self.conversation.registry.permissions.respond(request.id, choice)
            self._hide_approval()
            if self._approval_request is None and not self._generating:
                self._status("")
            self._tick()
