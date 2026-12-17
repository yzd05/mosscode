import asyncio
from contextlib import aclosing, suppress
from pathlib import Path
from time import monotonic, perf_counter

from rich.cells import cell_len
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Static

from .agents.tasks import STATUS_LABELS, Announcer
from .appearance import (
    BRAND_COLOR,
    COMMAND_HIGHLIGHT_COLOR,
    ERROR_COLOR,
    MUTED_COLOR,
    OPERATION_COLOR,
    PARAMETER_COLOR,
    RULE_COLOR,
    TERMINAL_CSS,
    TOOL_SUCCESS_COLOR,
    USER_MESSAGE_BACKGROUND,
    USER_MESSAGE_COLOR,
    compact_notice,
    startup_banner,
)
from .builtin_commands import (
    BUILTIN,
    clean_text,
    confirm_tasks,
    offer_trust,
    open_sessions,
)
from .catalog import tokens_label
from .choice_list import KeyboardOptions
from .clipboard import read_clipboard_async
from .commands import CommandRegistry, Hint, parse_input
from .config import ProviderConfig, Settings, is_loopback_url, provider_display_name
from .conversation import Conversation, MemoryUpdated, Notice
from .goal import GOAL, GoalStep, elapsed_text
from .images import ProcessedImage
from .mentions import FileIndex
from .messages import (
    STOPPED_EARLY,
    AutoContinue,
    CompactFailed,
    CompactFinished,
    CompactStarted,
    Completed,
    ContextCollapsed,
    Delta,
    FilesAttached,
    IterationProgress,
    ProviderError,
    ReplyRetry,
    ResponseBoundary,
    ResultsCleared,
    Retrying,
    RunStopped,
    ToolProgress,
    UsageUpdate,
    UserInput,
)
from .permissions import CHOICES, MODE_BADGES, Answer, ApprovalRequest, QuestionRequest
from .reasoning import status_thinking_label
from .sandbox import badge as sandbox_badge
from .scrollback import StreamingMarkdown, TranscriptMarkdown, commit_transcript, message_row, redraw_transcript
from .todo import completed as todos_completed
from .tools import shell_label
from .tui_connect import _ConnectMixin
from .tui_hints import _PromptInputMixin
from .tui_model_picker import _ModelPickerMixin, _UnconfiguredProvider
from .tui_panels import _CommandUIMixin
from .tui_views import (
    CANCELLED_COMPACT,
    CHOICE_LABELS,
    DETAIL_ROWS,
    DIFF_ROWS,
    DOUBLE_ESCAPE,
    MODE_COLORS,
    MODE_CYCLE,
    NEW_FILE_ROWS,
    RECENT_TOOLS,
    RESUMED_MESSAGES,
    SHELL_HEAD,
    SHELL_TAIL,
    SPINNER,
    STAGE_ROOM,
    TODO_PANEL_ROWS,
    TOOL_MARKS,
    Attachment,
    ChatEntry,
    CompactRow,
    ConfigTrustApp,
    ConnectPanel,
    MCPTrustApp,
    ModelPanel,
    PlanEntry,
    PromptArea,
    ProviderSelectApp,
    QuestionOptions,
    SessionInfo,
    ShellRow,
    TerminalApp,
    ToolEntry,
    _writes_only,
    activity_line,
    activity_row,
    agent_detail,
    answer_lines,
    attached_line,
    choice_label,
    choice_prompt,
    describe_call,
    diff_rows,
    image_lines,
    memory_line,
    plan_text,
    preview_text,
    recent_tools_line,
    resumed_rows,
    rewound_image,
    shell_heading,
    shell_name,
    shell_output,
    todo_panel,
    tool_display_name,
    tool_state,
    turn_details_block,
    user_row,
)
from .usage import approx_tokens, last_cache_hit_rate

__all__ = [
    "Attachment",
    "CANCELLED_COMPACT",
    "CHOICE_LABELS",
    "ChatEntry",
    "CompactRow",
    "ConfigTrustApp",
    "ConnectPanel",
    "DETAIL_ROWS",
    "DIFF_ROWS",
    "DOUBLE_ESCAPE",
    "MCPTrustApp",
    "MODE_COLORS",
    "MODE_CYCLE",
    "ModelPanel",
    "MossCodeApp",
    "NEW_FILE_ROWS",
    "PlanEntry",
    "PromptArea",
    "ProviderSelectApp",
    "QuestionOptions",
    "RECENT_TOOLS",
    "RESUMED_MESSAGES",
    "SHELL_HEAD",
    "SHELL_TAIL",
    "SPINNER",
    "STAGE_ROOM",
    "SessionInfo",
    "ShellRow",
    "StreamingMarkdown",
    "TODO_PANEL_ROWS",
    "TOOL_MARKS",
    "TerminalApp",
    "ToolEntry",
    "TranscriptMarkdown",
    "_writes_only",
    "activity_line",
    "activity_row",
    "agent_detail",
    "answer_lines",
    "attached_line",
    "choice_label",
    "choice_prompt",
    "describe_call",
    "diff_rows",
    "image_lines",
    "memory_line",
    "message_row",
    "monotonic",
    "perf_counter",
    "plan_text",
    "preview_text",
    "recent_tools_line",
    "resumed_rows",
    "rewound_image",
    "shell_heading",
    "shell_name",
    "shell_output",
    "todo_panel",
    "tool_state",
    "turn_details_block",
    "user_row",
]


class MossCodeApp(_PromptInputMixin, _CommandUIMixin, _ModelPickerMixin, _ConnectMixin, TerminalApp[None]):
    TITLE = "MossCode"
    SUB_TITLE = ""
    muted_color = MUTED_COLOR

    def _now(self) -> float:
        return monotonic()

    async def _read_clipboard(self):
        return await read_clipboard_async()

    CSS = (
        TERMINAL_CSS
        + """
    Screen { background: $background; color: $foreground; padding: 0 2; overflow: hidden hidden; }
    Screen:inline { height: auto; border: none; }
    #banner { height: auto; margin: 1 0; }
    /* Each block in the scrollback ends with a blank row: that row is the gap above whatever is live, so nothing
       live adds one of its own at the top. */
    #chat { height: auto; max-height: 100vh; scrollbar-size: 1 0; }
    .entry { height: auto; padding: 0; margin-bottom: 1; background: $background; }
    .message-row { height: auto; }
    .user-entry .message-row, .user-entry .message-row > Static {
        background: USER_MESSAGE_BACKGROUND !important; color: USER_MESSAGE_COLOR !important;
    }
    .message-marker { width: 2; height: 1; text-style: bold; }
    .user-message, .response-content { width: 1fr; height: auto; }
    .thinking, .answer { height: auto; padding: 0; margin: 0; background: $background; }
    .thinking { height: auto; padding: 0 0 0 2; color: MUTED_COLOR !important; }
    .thinking-label { height: auto; color: MUTED_COLOR !important; }
    .entry.has-thinking .message-row { margin-top: 1; }
    .turn-summary { height: auto; margin-top: 1; color: MUTED_COLOR !important; }
    #status { height: auto; margin-top: 0; color: $text-muted; }
    #queue { height: auto; margin-bottom: 1; padding: 0 1; }
    #todo-panel { height: auto; max-height: 6; margin-bottom: 1; padding: 0 1; }
    #attachments { height: auto; margin-bottom: 1; padding: 0 1; color: MUTED_COLOR !important; }
    .image-notes { height: auto; }
    #activity { height: 1; padding: 0; }
    #activity.spaced { margin-bottom: 1; }
    #activity.idle { height: 0; margin-bottom: 0; }
    #input-row { height: auto; padding: 0 1; border-top: solid RULE_COLOR; border-bottom: solid RULE_COLOR; }
    #input-row.mode-plan { border-top: solid OPERATION_COLOR; border-bottom: solid OPERATION_COLOR; }
    #input-row.mode-shell { border-top: solid OPERATION_COLOR; border-bottom: solid OPERATION_COLOR; }
    #input-row.mode-acceptEdits { border-top: solid TOOL_SUCCESS_COLOR; border-bottom: solid TOOL_SUCCESS_COLOR; }
    #input-row.mode-bypassPermissions { border-top: solid ERROR_COLOR; border-bottom: solid ERROR_COLOR; }
    #input-prefix { width: 2; height: 1; color: BRAND_COLOR !important; text-style: bold; }
    #input-prefix.shell { color: OPERATION_COLOR !important; }
    #prompt { width: 1fr; height: auto; max-height: 8; border: none; padding: 0; background: $background; }
    #prompt > .text-area--placeholder { color: MUTED_COLOR !important; }
    #prompt:focus { border: none; background-tint: transparent; }
    #command-hints { height: auto; max-height: 7; border: none; padding: 0 1; }
    #command-hints > .option-list--option-highlighted { color: COMMAND_HIGHLIGHT_COLOR !important; text-style: bold; }
    /* Grey like the status line below it; a blank row keeps the two apart. */
    #command-help { height: 1; margin-bottom: 1; color: MUTED_COLOR !important; padding: 0 1; }
    #model-panel { width: 1fr; height: auto; padding: 0 1; border-top: solid PARAMETER_COLOR; border-bottom: solid PARAMETER_COLOR; }
    #model-title, #model-help { height: 1; }
    #model-effort { height: 1; margin-top: 1; }
    #model-filter { height: 1; border: none; padding: 0; background: $background; margin: 0; }
    #model-filter:focus { border: none; background-tint: transparent; }
    #model-help, #approval-help, #question-help, #connect-help { color: MUTED_COLOR !important; }
    #models { height: auto; max-height: 8; border: none; padding: 0; }
    #models > .option-list--option-highlighted { color: COMMAND_HIGHLIGHT_COLOR !important; text-style: bold; }
    #connect-panel {
        width: 1fr; height: auto; padding: 0 1;
        border-top: solid OPERATION_COLOR; border-bottom: solid OPERATION_COLOR;
    }
    #connect-title, #connect-help { height: 1; }
    #connect-status { height: auto; color: MUTED_COLOR !important; }
    #connect-input { height: 1; border: none; padding: 0; background: $background; margin: 0; }
    #connect-input:focus { border: none; background-tint: transparent; }
    #connect-options { height: auto; max-height: 8; border: none; padding: 0; }
    #connect-options > .option-list--option-highlighted { color: COMMAND_HIGHLIGHT_COLOR !important; text-style: bold; }
    /* A card waiting for an answer takes the prompt's place, between two rules as the prompt is. */
    #approval-panel {
        height: auto; max-height: 16; padding: 0 1;
        border-top: solid OPERATION_COLOR; border-bottom: solid OPERATION_COLOR;
    }
    #approval-detail { height: auto; max-height: 20; }
    #approval-options { height: 4; margin-top: 1; border: none; padding: 0; }
    #approval-options > .option-list--option-highlighted { color: COMMAND_HIGHLIGHT_COLOR !important; text-style: bold; }
    #approval-help { height: auto; }
    #question-panel { height: auto; padding: 0 1; border-top: solid OPERATION_COLOR; border-bottom: solid OPERATION_COLOR; }
    #question-detail, #question-help { height: auto; }
    #question-options { height: auto; border: none; padding: 0; }
    #question-options > .option-list--option-highlighted { color: COMMAND_HIGHLIGHT_COLOR !important; text-style: bold; }
    .local-note { height: auto; margin: 0 0 1 2; color: $text-muted; }
    .resumed-entry { height: auto; margin-bottom: 1; }
    .tool-entry { height: auto; margin-bottom: 1; }
    /* A long list scrolls with a thin bar in the rules' grey; the theme's would be a block of near-black that
       stands out against the terminal's own background. */
    OptionList {
        background: $background; scrollbar-size-vertical: 1;
        scrollbar-color: RULE_COLOR; scrollbar-color-hover: MUTED_COLOR; scrollbar-color-active: MUTED_COLOR;
    }
    """.replace("COMMAND_HIGHLIGHT_COLOR", COMMAND_HIGHLIGHT_COLOR)
        .replace("PARAMETER_COLOR", PARAMETER_COLOR)
        .replace("USER_MESSAGE_BACKGROUND", USER_MESSAGE_BACKGROUND)
        .replace("USER_MESSAGE_COLOR", USER_MESSAGE_COLOR)
        .replace("OPERATION_COLOR", OPERATION_COLOR)
        .replace("TOOL_SUCCESS_COLOR", TOOL_SUCCESS_COLOR)
        .replace("ERROR_COLOR", ERROR_COLOR)
        .replace("BRAND_COLOR", BRAND_COLOR)
        .replace("MUTED_COLOR", MUTED_COLOR)
        .replace("RULE_COLOR", RULE_COLOR)
    )
    BINDINGS = [
        Binding("escape", "cancel", "取消生成", priority=True, show=False),
        Binding("ctrl+c", "cancel_task", "取消任务", priority=True, show=False),
        Binding("ctrl+q", "quit", "退出", priority=True, show=False),
        Binding("up", "move_hint(-1)", priority=True, show=False),
        Binding("down", "move_hint(1)", priority=True, show=False),
        Binding("left", "model_effort(-1)", priority=True, show=False),
        Binding("right", "model_effort(1)", priority=True, show=False),
        Binding("tab", "complete_hint", priority=True, show=False),
        Binding("shift+tab", "cycle_mode", priority=True, show=False),
        Binding("ctrl+b", "background", priority=True, show=False),
        Binding("ctrl+o", "toggle_details", "展开详情", priority=True, show=False),
        Binding("alt+m", "open_models", priority=True, show=False),
        Binding("ctrl+d", "model_set_default", priority=True, show=False),
        Binding("ctrl+f", "model_toggle_favorite", priority=True, show=False),
        Binding("ctrl+r", "model_refresh_live", priority=True, show=False),
        Binding("ctrl+n", "model_open_connect", priority=True, show=False),
        Binding("enter", "complete_hint(False)", priority=True, show=False),
    ]

    def __init__(
        self,
        conversation: Conversation,
        provider_name: str,
        *,
        settings: Settings | None = None,
        model: str = "",
        provider_factory=None,
        resume: str | None = None,
        commands: CommandRegistry | None = None,
        initial_prompt: str | None = None,
    ) -> None:
        super().__init__()
        self.conversation = conversation
        self._resume = resume
        self._initial_prompt = initial_prompt
        self._panel_rows = 0
        self._pick = None
        self._on_cancel = None
        self._model_picker_active = False
        self._model_picker_choices = []
        self._model_picker_filtered = []
        self._connect_step = ""
        self._connect_history = []
        self._connect_choices = []
        self._connect_status_text = Text("")
        self._last_delta_tick = 0.0
        self._model_switch_lock = asyncio.Lock()
        self._hooks_confirmed = False
        self.commands = commands if commands is not None else BUILTIN.with_skills(conversation.skills)[0]
        self.provider_name = self._banner_provider = provider_name
        self.settings, self.model = settings, model
        self._configured_providers = settings.providers if settings is not None else ()
        self._installed_provider_config: ProviderConfig | None = conversation.provider_config or next(
            (item for item in self._configured_providers if item.name == provider_name),
            None,
        )
        self._banner_model: str = model or (
            self._installed_provider_config.model if self._installed_provider_config is not None else ""
        )
        if provider_factory is None:
            from .providers import create_provider as provider_factory
        self.provider_factory = provider_factory
        self._reply_task: asyncio.Task[None] | None = None
        self._generating = False
        self._active_reply: ChatEntry | None = None
        self._closing = False
        self.started = 0.0
        self._round_started = 0.0
        self._iteration = 0
        self._iteration_limit = 25
        self._usage = conversation.total_usage
        self._status_note = ""
        self._stage_note = ""
        self._activity_shown: tuple | None = None
        self._recent_tools: dict[ToolEntry, None] = {}
        self._mcp_notices: list[str] = []
        self._retry_notice = ""
        self._hint_until = 0.0
        self._escape_at = 0.0
        self._hint_choices: list[Hint] = []
        self._hint_value = ""
        self._mention_cursors: list[int] = []
        self._file_index: FileIndex | None = None
        self._indexing = False
        self._dismissed_prompt: str | None = None
        self._scrollback_lock = asyncio.Lock()
        self._history: list = []
        self._width: int | None = None
        self._redraw_timer = None
        self._approval_request: ApprovalRequest | None = None
        self._approval_text = Text()
        self._approval_queue: list[ApprovalRequest] = []
        self._question: QuestionRequest | None = None
        self._question_waiting: QuestionRequest | None = None
        self._question_step = 0
        self._question_answers: list[Answer | None] = []
        self._question_checked: set[int] = set()
        self._question_typing = False
        self._question_draft = ""
        self._todo_shown: tuple | None = None
        self._todo_dismissed: tuple = ()
        self._startup_task = None
        self._compacting: float | None = None
        self._compact_row: CompactRow | None = None
        self._shell_row: ShellRow | None = None
        self._context_share: tuple[str, str, int, bool] | None = None
        self._agent_rows: dict[str, ToolEntry] = {}
        self._notify_waiting = False
        self._goal_checking = False
        self._announce = Announcer(self._task_note)
        self._show_details = False
        self._last_turn_entries: list[ChatEntry | ToolEntry] = []
        self._settings_stamp: tuple[str, int, int] | None = None
        self._disk_config_snapshot: tuple[str | None, dict[str, str]] = (
            self.settings.default_provider if self.settings is not None else None,
            {p.name: p.model for p in self._configured_providers},
        )
        self._last_config_poll = 0.0
        source_init = getattr(self.settings, "source", None) if self.settings is not None else None
        if source_init is not None:
            with suppress(OSError):
                st = Path(source_init).stat()
                self._settings_stamp = (str(Path(source_init)), st.st_mtime_ns, st.st_size)

    def _banner_label(self) -> str:
        preset_suffix = " · local-small" if getattr(self.conversation, "preset", "standard") == "local-small" else ""
        if self.settings is None:
            return self.provider_name + preset_suffix
        cfg = getattr(self, "_installed_provider_config", None) or next(
            (item for item in self.settings.providers if item.name == self.provider_name),
            None,
        )
        label = provider_display_name(cfg) if cfg is not None else provider_display_name(self.provider_name)
        active_model = self.model or (cfg.model if cfg is not None else "")
        base = f"{label} · {active_model}" if active_model else label
        return base + preset_suffix

    def _expert_stop_hint(self) -> str:
        cfg = self.conversation.provider_config
        if cfg is None or not is_loopback_url(cfg.base_url):
            return ""
        if self.settings is None or self.settings.sandbox.network == "none":
            return ""
        has_backup = any(item.name != self.provider_name for item in self.settings.providers)
        if has_backup:
            return "  提示：输入 /expert 并按 Ctrl+G 可提取本次脱敏失败证据，单次请求云端结构化补丁。"
        return "  提示：如需云端单次协助，可先用 /connect 添加备用提供商，再运行 /expert（Ctrl+G 带入失败证据）。"

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="chat"):
            yield SessionInfo(startup_banner(self._banner_label()), id="banner")
        yield Static("", id="activity", classes="idle", markup=False)
        todo = Static("", id="todo-panel", markup=False)
        todo.display = False
        yield todo
        queue = Static("", id="queue", markup=False)
        queue.display = False
        yield queue
        attachments = Static("", id="attachments", markup=False)
        attachments.display = False
        yield attachments
        with Horizontal(id="input-row"):
            yield Static("❯", id="input-prefix")
            prompt = PromptArea(placeholder="想做些什么？输入 / 查看命令，@ 引用文件，! 执行命令", id="prompt")
            prompt.take_queued = self._take_back_queued
            prompt.root = self._workspace_root
            yield prompt
        panel = ModelPanel(id="model-panel")
        panel.display = False
        yield panel
        connect = ConnectPanel(id="connect-panel")
        connect.display = False
        yield connect
        with Vertical(id="approval-panel") as approval:
            approval.display = False
            yield Static("", id="approval-detail", markup=False)
            yield KeyboardOptions(*(choice_prompt(CHOICE_LABELS[choice]) for choice in CHOICES), id="approval-options")
            yield Static("↑↓ 选择 · Enter 确认 · Esc 拒绝 · Ctrl+C 取消", id="approval-help", markup=False)
        with Vertical(id="question-panel") as question:
            question.display = False
            yield Static("", id="question-detail", markup=False)
            yield QuestionOptions(id="question-options")
            yield Static("", id="question-help", markup=False)
        hints = KeyboardOptions(id="command-hints")
        hints.can_focus = False
        hints.display = False
        yield hints
        help_line = Static("", id="command-help", markup=False)
        help_line.display = False
        yield help_line
        yield SessionInfo(Text(""), id="status")

    def on_mount(self) -> None:
        super().on_mount()
        if self.conversation.registry:
            self.conversation.registry.permissions.interactive = True
        self.conversation.on_memory = self._on_memory
        self.conversation.on_tasks = self._schedule_notify
        self.conversation.tasks.on_change = self._on_task_change
        subagents = getattr(self.conversation, "subagents", None)
        if subagents is not None:
            subagents.on_approval = self._member_approval
            subagents.on_approval_settled = self._withdraw_approval
        if self.conversation.context_root is not None:
            self.conversation.start_worktree_cleanup(
                lambda report: self.conversation._hook_notice(clean_text(report, automatic=True))
            )
        self.query_one("#prompt", PromptArea).focus()
        self._width = self.size.width
        self._status("")
        self.set_interval(0.2, self._tick)
        self.set_interval(0.5, self._refresh_todos)
        self.call_later(self._refresh_layout)
        self.call_after_refresh(self._commit_ready_transcript)
        if self._resume:
            self._start_resume(self._resume, startup=True)
        elif self.conversation.mcp_manager is not None or self.conversation.context_root is not None:
            self._startup_task = asyncio.create_task(self._initialize())
        elif self._resume == "":
            self.call_later(open_sessions, self._command_context())
        elif self._initial_prompt:
            self.call_later(self._send_initial)

    async def _send_initial(self) -> None:
        text, self._initial_prompt = self._initial_prompt, None
        if text and text.strip() and not self._closing:
            field = self.query_one("#prompt", PromptArea)
            await self.on_prompt_area_submitted(PromptArea.Submitted(field, text))

    async def _confirm_hooks(self) -> None:
        """Untrusted project hook files are confirmed before the first session_start."""
        if self._hooks_confirmed:
            return
        self._hooks_confirmed = True
        done = asyncio.get_running_loop().create_future()

        async def finished() -> None:
            if not done.done():
                done.set_result(None)

        await offer_trust(self, self.conversation.hooks, finished)
        await done

    async def _initialize(self):
        try:
            await self._confirm_hooks()
            for notice in await self.conversation.start(wait_mcp=False, on_mcp=self._on_mcp_update):
                await self._local_note("└ " + notice)
            await self._commit_ready_transcript()
        except Exception:
            await self._local_note("└ 启动初始化失败；请检查配置后重新启动。")
        finally:
            if not self._closing and not self._generating:
                self._status("")
        if self._initial_prompt and not self._closing:
            await self._send_initial()
        if self._resume == "" and not self._closing:
            self._resume = None
            await open_sessions(self._command_context())

    def _on_mcp_update(self, status) -> None:
        if self._closing:
            return
        if status.state != "ready":
            if self._task_running:
                self._mcp_notices.append(status.notice())
            else:
                self.call_later(self._local_note, "└ " + status.notice())
        if not self._generating:
            self._status(self._status_note)

    def _on_memory(self, event) -> None:
        """From the background extractor; a running task's output stays contiguous, so wait for it."""
        if self._closing:
            return
        if isinstance(event, MemoryUpdated):
            text, style = "✎ 已更新记忆：" + "、".join(event.names), PARAMETER_COLOR
        else:
            text, style = "! " + event.text, OPERATION_COLOR
        if self._task_running:
            self._reply_task.add_done_callback(
                lambda _: self._closing or self.call_later(self._local_note, text, style)
            )
        else:
            self.call_later(self._local_note, text, style)
        self._usage = self.conversation.total_usage
        if not self._generating:
            self._status(self._status_note)

    def _on_task_change(self, task) -> None:
        if self._closing:
            return
        loop_info = getattr(task, "loop", None)
        if loop_info is not None:
            if task.status != "running" and not getattr(task, "stopped", False) and task.id not in self._announce.ended:
                self._announce.ended.add(task.id)
                reason = f"（{loop_info.end_reason}）" if getattr(loop_info, "end_reason", "") else ""
                self._task_note(f"定时巡检 {task.id} {STATUS_LABELS.get(task.status, task.status)}{reason}")
        else:
            self._announce(task)
        row = self._agent_rows.get(task.call_id) if task.call_id else None
        if row is not None:
            row.subagent = task
            row.progress(task)
        if not self._generating:
            self._status(self._status_note)

    def _refresh_todos(self) -> None:
        """The main conversation's checklist above the prompt; updated only when it changes."""
        if self._closing or not self.query("#todo-panel"):
            return
        items = self.conversation.todos
        shown = items if items and items != self._todo_dismissed else None
        if shown == self._todo_shown:
            return
        self._todo_shown = shown
        panel = self.query_one("#todo-panel", Static)
        panel.display = shown is not None
        if shown is not None:
            panel.update(todo_panel(shown))
        self.call_later(self._fit_chat)

    def _place_prompt(self) -> None:
        """A card waiting for an answer stands where the prompt was; the prompt returns when typing '其他'."""
        if not self.query("#input-row"):
            return
        card = (
            self.query_one("#model-panel").display
            or self.query_one("#connect-panel").display
            or self.query_one("#approval-panel").display
            or (self.query_one("#question-panel").display and not self._question_typing)
        )
        shown = not card
        self.query_one("#input-row").display = shown
        if not shown:
            self.query_one("#command-hints").display = self.query_one("#command-help").display = False

    def _focus_home(self) -> None:
        """Return keyboard focus to the prompt input."""
        self.query_one("#prompt", PromptArea).focus()

    def _task_note(self, text: str) -> None:
        """Like memory notes, a running task's output stays contiguous."""
        if self._task_running:
            self._reply_task.add_done_callback(
                lambda _: self._closing or self.call_later(self._local_note, "└ " + text)
            )
        else:
            self.call_later(self._local_note, "└ " + text)

    def _schedule_notify(self) -> None:
        """Background results wait while the main agent is busy, then start a turn of their own."""
        if self._closing:
            return
        if not self._task_running:
            self.call_later(self._start_notify)
        elif not self._notify_waiting:
            self._notify_waiting = True
            self._reply_task.add_done_callback(self._notify_after)

    def _notify_after(self, _) -> None:
        self._notify_waiting = False
        if not self._closing:
            self.call_later(self._start_notify)

    async def _start_notify(self) -> None:
        if self._closing or not self.conversation.notifications or self.screen.is_modal:
            return
        if self._task_running:
            self._schedule_notify()
            return
        await self._start_request("", show_user=False, notify=True)

    def action_background(self) -> None:
        """Ctrl+B moves every foreground command and sub-agent to the background; Esc still cancels."""
        commands = getattr(self.conversation, "commands", None)
        moved = commands.detach_foreground() if commands is not None else 0
        count = self.conversation.tasks.detach_foreground()
        parts = [f"{moved} 个命令" if moved else "", f"{count} 个子 Agent" if count else ""]
        self._hint_until = monotonic() + 2
        if moved or count:
            moved_text = "和".join(part for part in parts if part)
            self._status(f"已把 {moved_text}{' ' if moved_text[-1].isascii() else ''}转入后台")
        else:
            self._status("没有在前台运行的命令或子 Agent")

    async def action_toggle_details(self) -> None:
        """Ctrl+O toggles expanded thinking blocks and full tool outputs/diffs."""
        self._show_details = not self._show_details
        chat = self.query_one("#chat", VerticalScroll)
        live = [w for w in chat.children if isinstance(w, (ChatEntry, ToolEntry))]
        for widget in live:
            widget.set_details(self._show_details)
        has_live_turn = any(isinstance(w, ToolEntry) or (isinstance(w, ChatEntry) and w.speaker != "You") for w in live)
        if self._show_details and not has_live_turn and self._last_turn_entries:
            block = turn_details_block(self._last_turn_entries)
            if block is not None and not self._closing and not self._exit and chat.is_attached:
                note = Static(block, classes="local-note")
                note.transcript = block
                await chat.mount(note)
                chat.anchor()
                await self._commit_ready_transcript()
        self._hint("详情视图已开启（Ctrl+O 收起）" if self._show_details else "详情视图已收起（Ctrl+O 展开）")
        self.call_later(self._fit_chat)

    async def action_quit(self) -> None:
        async def leave() -> None:
            self.exit()

        await confirm_tasks(self, self.conversation, leave)

    def on_resize(self, event: events.Resize) -> None:
        self.call_later(self._refresh_layout)
        width, self._width = self._width, event.size.width
        if self.is_inline and width is not None and width != event.size.width:
            if self._redraw_timer is not None:
                self._redraw_timer.stop()
            self._redraw_timer = self.set_timer(0.2, self._redraw_after_resize)

    async def _redraw_after_resize(self) -> None:
        self._redraw_timer = None
        if self._closing:
            return
        async with self._scrollback_lock:
            with self.batch_update():
                redraw_transcript(self, self._history)

    def on_session_info_resized(self) -> None:
        self._fit_chat()

    def _refresh_layout(self) -> None:
        if self.query("#banner"):
            self.query_one("#banner", Static).update(startup_banner(self._banner_label()))
        self._status(self._status_note)
        self._fit_chat()
        if self._hint_choices:
            self._refresh_hints(self.query_one("#prompt", PromptArea).value)

    def _fit_chat(self) -> None:
        if not self.is_running or not self.query("#chat") or not self.query("#status"):
            return
        input_row = self.query_one("#input-row")
        prompt_rows = min(8, max(1, self.query_one("#prompt", PromptArea).wrapped_document.height))
        reserved = self.screen.styles.gutter.height + max(1, self.query_one("#status").outer_size.height)
        if input_row.display:
            reserved += max(2 + prompt_rows, input_row.region.height) + input_row.styles.margin.height
        has_lower_panels = any(
            panel.display for selector in ("#todo-panel", "#queue", "#attachments") for panel in self.query(selector)
        )
        for activity in self.query("#activity"):
            active = activity.display and not activity.has_class("idle")
            activity.set_class(active and has_lower_panels, "spaced")
            if active:
                reserved += 2 if has_lower_panels else 1
        queue = self.query_one("#queue")
        if queue.display:
            reserved += 1 + min(4, len(self.conversation.queued))
        todo = self.query_one("#todo-panel")
        if todo.display:
            reserved += 1 + (
                1 if self._todo_shown is None else min(6, len(str(todo_panel(self._todo_shown)).splitlines()))
            )
        if self.query_one("#model-panel").display:
            extra = (1 if self.query_one("#model-filter").display else 0) + (
                2 if self.query("#model-effort") and self.query_one("#model-effort").display else 0
            )
            reserved += 4 + extra + min(8, self._panel_rows)
        if self.query_one("#connect-panel").display:
            opt_rows = (
                min(8, max(1, len(self._connect_choices)))
                if self.query_one("#connect-options").display
                else (1 if self.query_one("#connect-input").display else 0)
            )
            fixed = 4 + opt_rows
            limit = max(fixed, self.size.height - reserved - 1)
            self.query_one("#connect-panel").styles.max_height = limit
            status_widget = self.query_one("#connect-status")
            status_rows = 0
            if status_widget.display and self._connect_status_text.plain:
                status_cap = max(1, limit - fixed)
                status_widget.styles.max_height = status_cap
                width = max(10, self.size.width - self.screen.styles.gutter.width - 2)
                status_rows = min(status_cap, len(self._connect_status_text.wrap(self.console, width)))
            else:
                status_widget.styles.max_height = None
            reserved += min(limit, fixed + status_rows)
        if self.query_one("#approval-panel").display:
            fixed = 5 + (len(self._approval_request.choices) if self._approval_request else 4)
            limit = max(fixed, self.size.height - reserved - 1)
            self.query_one("#approval-panel").styles.max_height = limit
            self.query_one("#approval-detail").styles.max_height = min(20, max(1, limit - fixed))
            width = max(10, self.size.width - self.screen.styles.gutter.width - 2)
            preview = len(self._approval_text.wrap(self.console, width))
            reserved += min(limit, fixed + min(20, preview))
        if self.query_one("#question-panel").display and self._question is not None:
            question = self._question.questions[self._question_step]
            width = max(10, self.size.width - 2)
            reserved += 4 + -(-cell_len(question.question) // width) + len(question.options) + 1
        hints = self.query_one("#command-hints")
        hint_limit = min(8, max(1, self.size.height - reserved - 3))
        if hints.styles.max_height is None or hints.styles.max_height.value != hint_limit:
            hints.styles.max_height = hint_limit
        hint_rows = min(len(self._hint_choices), hint_limit)
        hints.styles.height = max(1, hint_rows)
        if hints.display:
            reserved += hint_rows + 2
        chat = self.query_one("#chat")
        available = max(1, self.size.height - reserved)
        if chat.styles.max_height is None or chat.styles.max_height.value != available:
            chat.styles.max_height = available

    async def _commit_ready_transcript(self) -> None:
        if not self.is_inline or self._closing:
            return
        async with self._scrollback_lock:
            chat = self.query_one("#chat", VerticalScroll)
            ready, renderables = [], []
            for widget in list(chat.children):
                if isinstance(widget, ChatEntry):
                    if widget.speaker != "You" and widget.phase not in {"complete", "tools", "interrupted"}:
                        break
                    rendered = widget.transcript()
                elif isinstance(widget, ToolEntry):
                    if widget.elapsed is None:
                        break
                    rendered = widget.transcript
                elif isinstance(widget, CompactRow):
                    if widget.transcript is None:
                        break
                    rendered = widget.transcript
                elif widget.id == "banner":
                    rendered = startup_banner(self._banner_label())
                elif hasattr(widget, "transcript"):
                    rendered = widget.transcript
                else:
                    break
                ready.append(widget)
                if rendered is not None:
                    renderables.append(rendered)
            if ready:
                with self.batch_update():
                    if renderables:
                        commit_transcript(self, renderables)
                        self._history.extend(renderables)
                    await chat.remove_children(ready)
                    self._fit_chat()

    def _stage(self, note: str) -> None:
        """What the running task is doing, on the line above the prompt. A short hint keeps its place in
        the status bar until it expires; with no task running the note is an ordinary status note."""
        if not self._generating:
            self._status(note)
            return
        self._stage_note = note
        self._status(self._status_note if monotonic() < self._hint_until else "")

    def _paint_activity(self) -> None:
        activity = self.query("#activity")
        if not activity:
            return
        if not self._generating:
            self._stage_note = ""
        active = bool(self._generating and self._stage_note)
        line = activity.first(Static)
        has_lower_panels = any(
            panel.display for selector in ("#todo-panel", "#queue", "#attachments") for panel in self.query(selector)
        )
        spaced = active and has_lower_panels
        if (line.has_class("idle") == active) or (line.has_class("spaced") != spaced):
            line.set_class(not active, "idle")
            line.set_class(spaced, "spaced")
            self.call_later(self._fit_chat)
        now = monotonic()
        width = line.content_size.width
        states = tuple(row.state for row in self._recent_tools)
        shown = (self._stage_note, int(now * 5) if active else 0, states, width)
        if shown != self._activity_shown:
            self._activity_shown = shown
            line.update(activity_row(self._stage_note, now, states, width) if active else Text(""))

    def _record_tool(self, row: ToolEntry) -> None:
        """Keep a finished call's row for the activity line; a call reported twice keeps its place."""
        self._recent_tools[row] = None
        while len(self._recent_tools) > RECENT_TOOLS:
            del self._recent_tools[next(iter(self._recent_tools))]

    def _status(self, note: str) -> None:
        self._status_note = note
        self._paint_activity()
        muted = MUTED_COLOR
        text = Text()
        registry = self.conversation.registry
        mode = registry.permissions.mode if registry is not None else None
        for row in self.query("#input-row"):
            for name in MODE_COLORS:
                row.set_class(name == mode, f"mode-{name}")
        if registry is None:
            text.append("未启用工具", style="bold")
        else:
            color = MODE_COLORS.get(mode)
            text.append(MODE_BADGES[mode], style=f"bold {color}" if color else "bold")
            if badge := sandbox_badge():
                text.append(" · ", style=muted)
                colors = {"沙箱": TOOL_SUCCESS_COLOR, "沙箱·部分": OPERATION_COLOR}
                text.append(badge, style=colors.get(badge, ERROR_COLOR))
            if not self._generating and self.size.width >= 80:
                text.append(" (Shift+Tab 切换)", style=muted)
        active_model = self.model or (
            self._installed_provider_config.model if self._installed_provider_config is not None else ""
        )
        if self.provider_name != self._banner_provider or active_model != self._banner_model:
            text.append(" · " + self._banner_label(), style=muted)
        thinking_override = getattr(self.conversation, "thinking", None)
        thinking_cfg = self.conversation.provider_config or self._installed_provider_config
        thinking_display = status_thinking_label(thinking_cfg, thinking_override)
        if thinking_display is not None:
            level_label, unsupported = thinking_display
            if thinking_override is not None and self.conversation.thinking_problem() is not None:
                unsupported = True
            thinking_style = (
                OPERATION_COLOR if unsupported else PARAMETER_COLOR if level_label not in ("默认", "off") else muted
            )
            text.append(" · ", style=muted)
            text.append(
                f"思考 {level_label}" + ("（不支持）" if unsupported else ""),
                style=thinking_style,
            )
        if (goal := getattr(self.conversation, "goal", None)) is not None:
            if goal.paused:
                text.append(" · ◎ 目标已暂停", style=OPERATION_COLOR)
            else:
                text.append(f" · ◎ 目标 {elapsed_text(monotonic() - goal.started)}", style=TOOL_SUCCESS_COLOR)
        if note:
            stage, separator, rest = note.partition(" · ")
            stage_color = (
                ERROR_COLOR
                if stage.startswith("失败")
                else OPERATION_COLOR
                if self._generating or stage.startswith(("已取消", "已停止"))
                else None
            )
            text.append(" · ", style=muted)
            text.append(stage, style=stage_color)
            if separator:
                text.append(separator + rest, style=muted)
        manager = self.conversation.mcp_manager
        if manager is not None and manager.pending:
            total = len(manager.connections)
            text.append(f" · MCP 连接中 {total - manager.pending}/{total}", style=OPERATION_COLOR)
        queued = len(self.conversation.queued)
        if queued:
            text.append(f" · 已排队 {queued} 条", style=OPERATION_COLOR)
        tasks = self.conversation.tasks
        background = len(tasks.background())
        if background:
            text.append(f" · 后台任务 {background}", style=OPERATION_COLOR)
        commands = getattr(self.conversation, "commands", None)
        if any(not task.background and task.origin == "agent" for task in tasks.running()) or (
            commands is not None and commands.foreground_count()
        ):
            text.append(" · Ctrl+B 转入后台", style=OPERATION_COLOR)
        usage = Text()
        if self._usage.requests:
            if self._context_share is not None:
                used, window, percent, near = self._context_share
                usage.append(f"上下文 约 {used} / {window}（{percent}%）", style=OPERATION_COLOR if near else muted)
            active_reqs = self._usage.active_model_requests
            if active_reqs != 0 and (rate := last_cache_hit_rate(self._usage)) is not None:
                conv_requests = (
                    active_reqs if active_reqs is not None else (self._usage.requests - self._usage.side_requests)
                )
                warming = conv_requests == 1 and rate == 0
                cache_label = "缓存预热" if warming else f"缓存命中 {rate}%"
                cache_style = (
                    muted
                    if warming
                    else TOOL_SUCCESS_COLOR
                    if rate >= 80
                    else OPERATION_COLOR
                    if rate < 50 and conv_requests > 1
                    else muted
                )
                if usage:
                    usage.append(" · ", style=muted)
                usage.append(cache_label, style=cache_style)
        if usage:
            gap = self.size.width - self.screen.styles.gutter.width - text.cell_len - usage.cell_len
            text.append(" " * gap if gap >= 2 else " · ", style=muted)
            text.append_text(usage)
        status = self.query("#status")
        if not status:
            return
        status.first(Static).update(text)
        self.call_later(self._fit_chat)

    def _refresh_context(self) -> None:
        """Cached: the ticker repaints every 0.2s, the estimate changes only with the history."""
        estimate = self.conversation.context_estimate() if self._usage.requests else None
        if estimate is None:
            self._context_share = None
            return
        budget = self.conversation.budget
        self._context_share = (
            approx_tokens(estimate),
            tokens_label(budget.window),
            round(100 * estimate / budget.effective),
            estimate >= 0.8 * budget.auto_threshold,
        )

    def _tick(self) -> None:
        if not self.is_running:
            return
        self._paint_activity()
        now = monotonic()
        if (
            not self._closing
            and not self._generating
            and not self._task_running
            and not self.screen.is_modal
            and self._approval_request is None
            and self._question is None
            and (now - getattr(self, "_last_config_poll", 0.0)) >= 1.0
        ):
            self._last_config_poll = now
            self._poll_external_config_change()
        if self._approval_request is not None and not self._waiting(self._approval_request):
            self._hide_approval()
        if self._question is not None and not self._waiting(self._question):
            self._hide_question()
        if self._generating and self._shell_row is not None:
            self._shell_row.tick()
            if self._approval_request is not None:
                self._stage("等待确认 · Esc 拒绝 · Ctrl+C 取消")
                return
            self._stage(f"执行命令中 · {monotonic() - self._shell_row.started:.1f}s · Esc 取消")
            return
        if self._generating and self._goal_checking:
            self._stage(f"判断目标是否达成 · {monotonic() - self.started:.1f}s · Esc 暂停目标")
            return
        if self._generating and self._compacting is not None:
            if self._compact_row is not None:
                self._compact_row.tick()
            self._stage(f"压缩上下文中 · {monotonic() - self._compacting:.1f}s · Esc 取消")
            return
        if self._generating and self._active_reply is not None:
            if self._approval_request is not None:
                self._stage("等待确认 · Esc 拒绝 · Ctrl+C 取消")
                return
            if self._question is not None:
                self._stage(
                    "等待回答 · 输入回答后 Enter 提交 · Esc 返回选项"
                    if self._question_typing
                    else "等待回答 · Esc 不回答 · Ctrl+C 取消任务"
                )
                return
            if self._retry_notice:
                self._stage(self._retry_notice)
                return
            self._active_reply.refresh_timer()
            for row in self._agent_rows.values():
                if row.subagent is not None:
                    row.progress(row.subagent)
            if self._active_reply.phase == "waiting":
                label = "连接中" if (monotonic() - self._round_started) < 2.0 else "思考中"
            elif self._active_reply.phase == "parsing":
                tool_name = (
                    tool_display_name(self._active_reply.parsing_tool, shell_label(self.conversation.registry))
                    if self._active_reply.parsing_tool
                    else ""
                )
                label = f"生成工具参数（{tool_name}）" if tool_name else "生成工具参数中"
            else:
                label = {"thinking": "思考中", "streaming": "输出中", "tools": "执行工具中"}.get(
                    self._active_reply.phase, "处理中"
                )
            self._stage(
                f"{label} · {self._iteration}/{self._iteration_limit} 轮 · {monotonic() - self.started:.1f}s · Esc 取消"
            )

    @property
    def _task_running(self) -> bool:
        return self._reply_task is not None and not self._reply_task.done()

    async def on_prompt_area_submitted(self, event: PromptArea.Submitted) -> None:
        prompt = event.value
        field = event.text_area
        if self._question is not None and self._question_typing:
            if prompt.strip():
                question = self._question.questions[self._question_step]
                checked = tuple(question.options[i][0] for i in sorted(self._question_checked))
                self._next_question(Answer(checked, prompt.strip()))
            return
        parsed = parse_input(prompt, self.commands)
        if parsed.kind == "empty":
            return
        running_ok = (
            parsed.kind == "command"
            and parsed.command is not None
            and parsed.command.runs_while_running(parsed.argument)
        )
        if parsed.kind == "shell" and not parsed.text:
            self._hint_until = monotonic() + 2
            self._status("在 ! 后面输入要执行的命令；!! 开头只执行，不加入对话")
            return
        if self._task_running and not running_ok:
            if parsed.kind == "shell":
                self._hint_until = monotonic() + 2
                self._status("运行中不能执行 ! 命令，请在完成后发送 · Esc 取消")
                return
            if parsed.kind != "message":
                self._hint_until = monotonic() + 2
                self._status(
                    "运行中只能排队消息和使用 /tasks、/todo、/goal、/status、/worktree list，其他命令请在完成后发送 · Esc 取消"
                )
                return
            field.remember(prompt)
            field.clear()
            self.conversation.queue(parsed.text, field.images_in(parsed.text))
            self._refresh_queue()
            return
        field.remember(prompt)
        field.clear()
        self._dismissed_prompt = None
        self._refresh_hints("")
        if parsed.kind == "shell":
            await self._start_shell(parsed.text, keep=parsed.word == "!")
            return
        if parsed.kind != "message":
            await self._command(prompt.strip(), parsed)
            return
        await self._start_request(parsed.text, images=field.images_in(parsed.text))

    async def _start_request(
        self,
        prompt: str,
        *,
        show_user: bool = True,
        shown: tuple[str, ...] = (),
        command: str | None = None,
        fork=None,
        notify: bool = False,
        images: dict[str, ProcessedImage] | None = None,
        synthetic: str | None = None,
    ) -> None:
        if isinstance(self.conversation.provider, _UnconfiguredProvider):
            await self._local_note("! 尚未配置模型提供方，请输入 /connect 或 /config 完成配置。", OPERATION_COLOR)
            return
        chat = self.query_one("#chat", VerticalScroll)
        reply = ChatEntry("MossCode", show_details=self._show_details)
        self._active_reply = reply
        self._last_turn_entries = [reply]
        if show_user:
            for text in shown or (prompt,):
                await chat.mount(ChatEntry("You", text, self._image_notes(text)))
        await chat.mount(reply)
        chat.anchor()
        self.started = monotonic()
        self._round_started = self.started
        self._iteration = 0
        self._generating = True
        self._stage("连接中…")
        await self._commit_ready_transcript()
        self._reply_task = asyncio.create_task(self._respond(prompt, reply, command, fork, notify, images, synthetic))

    async def _respond(
        self,
        prompt: str,
        reply: ChatEntry,
        command: str | None = None,
        fork=None,
        notify: bool = False,
        images: dict[str, ProcessedImage] | None = None,
        synthetic: str | None = None,
    ) -> None:
        chat = self.query_one("#chat", VerticalScroll)
        tool_rows: dict[str, ToolEntry] = {}
        continuation = False
        completed = False
        if not notify:
            items = self.conversation.todos
            if items and todos_completed(items) == len(items):
                self._todo_dismissed = items
            self._refresh_todos()

        try:
            turn = (
                self.conversation.notify()
                if notify
                else self.conversation.reply(prompt, command=command, fork=fork, images=images, synthetic=synthetic)
            )
            async with aclosing(turn) as stream:
                async for event in stream:
                    if not isinstance(event, Retrying):
                        self._retry_notice = ""
                    if isinstance(event, IterationProgress):
                        self._iteration, self._iteration_limit = event.iteration, event.max_iterations
                        self._round_started = monotonic()
                        reply.phase = "waiting"
                        self._tick()
                    elif isinstance(event, UsageUpdate):
                        self._usage = event.total
                        self._refresh_context()
                        self._tick()
                    elif isinstance(event, CompactStarted):
                        await self._show_compact(event.manual, None if continuation else reply)
                    elif isinstance(event, (CompactFinished, CompactFailed, ResultsCleared, ContextCollapsed)):
                        await self._end_compact(
                            compact_notice(event), self._compact_style(event), None if continuation else reply
                        )
                        self._refresh_context()
                    elif isinstance(event, RunStopped):
                        completed = event.reason == "completed"
                        for result in event.results:
                            if result.call_id in tool_rows:
                                tool_rows[result.call_id].complete(result)
                                self._record_tool(tool_rows[result.call_id])
                        if event.reason in STOPPED_EARLY:
                            await self._local_note("└ " + event.notice)
                            if event.reason == "no_progress" and (expert_hint := self._expert_stop_hint()):
                                await self._local_note(expert_hint)
                            self._status(
                                "无有效进展已停止 · 可输入 /expert 求助或继续提问"
                                if event.reason == "no_progress"
                                else "已停止 · 可以继续提问"
                            )
                    elif isinstance(event, Retrying):
                        self._retry_notice = f"{event.reason} · {event.delay:.0f} 秒后重试（{event.attempt}/{event.max_attempts}）· Esc 取消"
                        self._stage(self._retry_notice)
                    elif isinstance(event, ReplyRetry):
                        if not continuation:
                            reply.discard()
                        self._hint(f"{event.reason}，重新请求（{event.attempt}/{event.max_attempts}）")
                    elif isinstance(event, AutoContinue):
                        await self._local_note("↻ " + event.text, PARAMETER_COLOR)
                        continuation = True
                        self._generating = True
                    elif isinstance(event, Delta):
                        if continuation:
                            reply = ChatEntry("MossCode", show_details=self._show_details)
                            reply.started = self.started
                            await chat.mount(reply)
                            self._active_reply = reply
                            self._last_turn_entries.append(reply)
                            continuation = False
                        prev_phase = reply.phase
                        reply.append(event)
                        now = monotonic()
                        if reply.phase != prev_phase or (now - self._last_delta_tick) >= 0.1:
                            self._last_delta_tick = now
                            self._tick()
                    elif isinstance(event, ResponseBoundary):
                        if continuation:
                            reply = ChatEntry("MossCode", show_details=self._show_details)
                            reply.started = self.started
                            await chat.mount(reply)
                            self._active_reply = reply
                            self._last_turn_entries.append(reply)
                        await reply.seal_tool_request(event.message)
                        tool_rows = {}
                        continuation = True
                    elif isinstance(event, ToolProgress):
                        if event.phase == "parsing":
                            if continuation:
                                reply = ChatEntry("MossCode", show_details=self._show_details)
                                reply.started = self.started
                                await chat.mount(reply)
                                self._active_reply = reply
                                self._last_turn_entries.append(reply)
                                continuation = False
                            reply.begin_tool_parsing(event.call.name)
                            self._tick()
                        else:
                            if event.phase == "running":
                                reply.phase = "tools"
                            row = tool_rows.get(event.call.id)
                            if row is None:
                                if event.call.name == "exit_plan_mode":
                                    plan = plan_text(event.call.arguments)
                                    if plan:
                                        await chat.mount(PlanEntry(plan))
                                row = ToolEntry(
                                    event,
                                    shell_label(self.conversation.registry),
                                    show_details=self._show_details,
                                )
                                tool_rows[event.call.id] = row
                                self._last_turn_entries.append(row)
                                if event.call.name == "agent":
                                    self._agent_rows[event.call.id] = row
                                await chat.mount(row)
                            if event.result is not None:
                                row.complete(event.result, event.elapsed)
                                self._record_tool(row)
                                if event.call.name == "todo_write":
                                    self._refresh_todos()
                                reply.phase = (
                                    "tools" if any(r.elapsed is None for r in tool_rows.values()) else "waiting"
                                )
                                if reply.phase == "waiting":
                                    self._round_started = monotonic()
                            self._tick()
                    elif isinstance(event, Notice):
                        await self._local_note("! " + event.text, OPERATION_COLOR)
                    elif isinstance(event, FilesAttached):
                        await chat.mount(self._note(attached_line(event.entries), PARAMETER_COLOR), before=reply)
                    elif isinstance(event, UserInput):
                        for text in event.texts:
                            await chat.mount(ChatEntry("You", text, self._image_notes(text)))
                        chat.anchor()
                        self._refresh_queue()
                    elif isinstance(event, ApprovalRequest):
                        self._show_approval(event)
                        if event.call_id in tool_rows:
                            row = tool_rows[event.call_id]
                            row.update(row._heading("running") + Text("\n  └ 等待用户确认…", style=OPERATION_COLOR))
                    elif isinstance(event, QuestionRequest):
                        self._show_question(event)
                        if event.call_id in tool_rows:
                            row = tool_rows[event.call_id]
                            row.update(row._heading("running") + Text("\n  └ 等待用户回答…", style=OPERATION_COLOR))
                    elif isinstance(event, Completed):
                        if continuation:
                            reply = ChatEntry("MossCode", show_details=self._show_details)
                            reply.started = self.started
                            await chat.mount(reply)
                            self._active_reply = reply
                            self._last_turn_entries.append(reply)
                        self._generating = False
                        await reply.finish(event.message, cut=event.stop_reason == "max_tokens")
                        self._status("")
                    await self._commit_ready_transcript()
        except asyncio.CancelledError:
            if not self._closing:
                reply.interrupted("已取消，部分回复未加入对话历史。已执行的工具结果保留。")
                self._status("已取消 · 可以重新发送")
        except ProviderError as exc:
            reply.interrupted(str(exc))
            self._status("失败 · 未完成正文未保存，已执行工具结果保留")
        except Exception:
            reply.interrupted("出现内部错误，请检查安装环境。")
            self._status("失败 · 未完成正文未保存，已执行工具结果保留")
        finally:
            if self._compact_row is not None:
                await self._end_compact(CANCELLED_COMPACT)
            self._generating = False
            self._compacting = None
            self._retry_notice = ""
            self._active_reply = None
            self._agent_rows = {}
            self._refresh_context()
            if not self._closing:
                self._hide_question()
                self._hide_approval()
                await self._commit_ready_transcript()
                field = self.query_one("#prompt", PromptArea)
                field.disabled = False
                if self._approval_request is None:
                    self._focus_home()
                queued = self.conversation.take_queued()
                if queued and completed:
                    text = "\n\n".join(queued)
                    self.call_later(self._start_request, text, shown=queued, images=field.images_in(text))
                elif queued:
                    field.value = "\n\n".join((*queued, field.value) if field.value.strip() else queued)
                if getattr(self.conversation, "goal", None) is not None and not (queued and completed):
                    self.call_later(self._start_goal_check)
                self._refresh_queue()
                notices, self._mcp_notices = self._mcp_notices, []
                for notice in notices:
                    await self._local_note("└ " + notice)

    async def _start_goal_check(self) -> None:
        """After a turn while a goal is set: judge it, then continue, end or pause."""
        if self._closing or self._task_running or getattr(self.conversation, "goal", None) is None:
            return
        self.started = monotonic()
        self._generating = self._goal_checking = True
        self._tick()
        self._reply_task = asyncio.create_task(self._check_goal())

    async def _check_goal(self) -> None:
        step = GoalStep("none")
        try:
            step = await self.conversation.goal_after_turn()
        except asyncio.CancelledError:
            if self._closing:
                raise
            step = self.conversation.pause_goal("判断时按了 Esc")
        finally:
            self._generating = self._goal_checking = False
        if self._closing:
            return
        if step.note:
            style = (
                TOOL_SUCCESS_COLOR if step.action == "met" else OPERATION_COLOR if step.action != "continue" else None
            )
            await self._local_note(step.note, style)
        self._status("")
        field = self.query_one("#prompt", PromptArea)
        queued = self.conversation.take_queued()
        if queued:
            text = "\n\n".join(queued)
            self.call_later(self._start_request, text, shown=queued, images=field.images_in(text))
            self._refresh_queue()
        elif step.action == "continue" and not self.conversation.notifications:
            self.call_later(self._start_request, step.prompt, show_user=False, synthetic=GOAL)

    def on_key(self, event: events.Key) -> None:
        if (
            self._approval_request is not None
            and self.query("#approval-panel")
            and self.query_one("#approval-panel").display
            and event.character in {"1", "2", "3", "4", "5"}
        ):
            idx = int(event.character) - 1
            if 0 <= idx < len(self._approval_request.choices):
                event.stop()
                event.prevent_default()
                self._answer_approval(self._approval_request.choices[idx])

    def action_cycle_mode(self) -> None:
        registry = self.conversation.registry
        if (
            registry is None
            or self._approval_request
            or self._question
            or self.query_one("#model-panel").display
            or self.query_one("#connect-panel").display
        ):
            return
        if self._generating:
            self._hint_until = monotonic() + 2
            self._status("运行中不能切换权限档位 · Esc 取消")
            return
        self.conversation.set_permission_mode(MODE_CYCLE[registry.permissions.mode])
        self._status("")

    def action_cancel(self) -> None:
        if self._question is not None:
            if self._question_typing:
                self._question_typing = False
                self.query_one("#prompt", PromptArea).value = self._question_draft
                other = len(self._question.questions[self._question_step].options)
                self._render_question(other)
            else:
                self._finish_question()
            return
        if self._approval_request:
            self._answer_approval("deny")
            return
        if self.query_one("#connect-panel").display:
            self._connect_back()
            return
        if self.query_one("#model-panel").display:
            cancel = self._on_cancel
            self._close_model_panel()
            if cancel is not None:
                self.call_later(cancel)
            return
        if self._hint_choices:
            self._dismissed_prompt = self.query_one("#prompt", PromptArea).value
            self._refresh_hints(self._dismissed_prompt)
            return
        queued = self._take_back_queued()
        if queued:
            self.query_one("#prompt", PromptArea).restore_queued(queued)
            self._hint_until = monotonic() + 2
            self._status("已取回排队消息，任务继续 · 再按 Esc 取消任务")
            return
        if not self._task_running and not self._generating and not self.query_one("#prompt", PromptArea).value:
            now = monotonic()
            if now - self._escape_at <= DOUBLE_ESCAPE:
                self._escape_at = 0.0
                self._open_rewind()
            else:
                self._escape_at = now
            return
        self.action_cancel_task()

    def action_cancel_task(self) -> None:
        if self._generating and self._reply_task and not self._reply_task.done():
            if not self._reply_task.cancelling():
                self._reply_task.cancel()

    async def on_unmount(self) -> None:
        self._closing = True
        if self.conversation.registry:
            self.conversation.registry.permissions.interactive = False
        if self._startup_task and not self._startup_task.done():
            self._startup_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._startup_task
        if self._reply_task and not self._reply_task.done():
            if not self._reply_task.cancelling():
                self._reply_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._reply_task
        await self.conversation.close()
