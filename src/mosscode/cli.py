from __future__ import annotations

import sys
from contextlib import aclosing
from pathlib import Path
from typing import TYPE_CHECKING

from .catalog import load_catalog
from .config import (
    LOCAL_SMALL_PRESET,
    ConfigError,
    Settings,
    config_candidates,
    confirm_project,
    find_config,
    load_settings,
    project_confirmed,
    project_notice,
    project_summary,
    settings_from_env,
    validate_runtime_preset,
)
from .launcher import is_terminal, parse_arguments

if TYPE_CHECKING:
    import argparse

    from .commands import CommandRegistry
    from .conversation import Conversation
    from .mcp_config import ProjectMCP
    from .messages import Message

BUILTIN = None
ConfigTrustApp = None
MCPTrustApp = None
MossCodeApp = None
ProviderSelectApp = None
create_default_registry = None
create_provider = None
load_mcp_settings = None


def _builtin():
    if BUILTIN is not None:
        return BUILTIN
    from .builtin_commands import BUILTIN as loaded

    return loaded


def _create_provider():
    if create_provider is not None:
        return create_provider
    from .providers import create_provider as loaded

    return loaded


def _create_default_registry():
    if create_default_registry is not None:
        return create_default_registry
    from .tools import create_default_registry as loaded

    return loaded


def _load_mcp_settings():
    if load_mcp_settings is not None:
        return load_mcp_settings
    from .mcp_config import load_mcp_settings as loaded

    return loaded


def _is_cli_error(exc: BaseException) -> bool:
    if isinstance(exc, ConfigError):
        return True
    for mod_name, attr in (
        ("mosscode.messages", "ProviderError"),
        ("mosscode.permissions", "PermissionConfigError"),
        ("mosscode.mcp_config", "MCPConfigError"),
        ("mosscode.tools.shell", "ShellNotFound"),
    ):
        mod = sys.modules.get(mod_name)
        if mod is not None and isinstance(exc, getattr(mod, attr)):
            return True
    return False


def _tui_attr(name: str):
    value = globals().get(name)
    if value is not None:
        return value
    from . import tui

    loaded = getattr(tui, name)
    globals()[name] = loaded
    return loaded


def _headless_input(
    text: str,
    commands: CommandRegistry | None = None,
    notices: tuple[str, ...] = (),
) -> tuple[str, str | None, str | None]:
    """-p sends messages, prompt commands and skills; returns (prompt, command, skill) or exits with 2.

    For a skill the prompt is its argument: the request is rendered once the tools are known.
    """
    from .commands import argument_problem, parse_input, unknown_note

    commands = _builtin() if commands is None else commands
    parsed = parse_input(text, commands)
    if parsed.kind in {"empty", "message", "shell"}:
        return (parsed.text if parsed.kind == "message" else text), None, None
    if parsed.kind == "unknown":
        problem = unknown_note(parsed, commands)
    elif parsed.command.kind == "local":
        problem = f"/{parsed.command.name} 只能在交互界面中使用。"
    else:
        problem = argument_problem(parsed.command, parsed.argument)
    if problem:
        for notice in notices:
            print(notice, file=sys.stderr)
        print(problem, file=sys.stderr)
        raise SystemExit(2)
    from .builtin_commands import typed

    if parsed.command.kind == "skill":
        return parsed.argument, typed(parsed.command, parsed.argument), parsed.command.skill
    return parsed.command.expand(parsed.argument), typed(parsed.command, parsed.argument), None


def _skill_prompt(conversation: Conversation, skill: str | None, prompt: str, report):
    """Check the skill's tools once MCP is up, then send it like the TUI does; returns (prompt, fork)."""
    if skill is None:
        return prompt, None
    found, rendered, notices = conversation.prepare_skill(skill, prompt)
    for notice in notices:
        report("notice", notice)
    if found.mode != "fork":
        return rendered, None
    from .skills import ForkRequest

    report("notice", f"在独立上下文中运行 Skill {found.name}")
    return rendered, ForkRequest(found, rendered)


def _arguments(arguments: str):
    import json

    try:
        return json.loads(arguments)
    except ValueError:
        return arguments


def _assistant(message: Message, usage, stop_reason: str | None) -> dict:
    return {
        "type": "assistant",
        "text": message.text,
        "tool_calls": [{"id": c.id, "name": c.name, "arguments": _arguments(c.arguments)} for c in message.tool_calls],
        "stop_reason": stop_reason,
        "usage": _usage_dict(usage),
    }


def _usage_dict(usage) -> dict | None:
    if usage is None:
        return None
    return {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cached_input_tokens": usage.cached_input_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
    }


def _emit(data: dict) -> None:
    import json

    print(json.dumps(data, ensure_ascii=False), flush=True)


def _compact_event(event) -> dict:
    from .messages import CompactFinished, CompactStarted, ContextCollapsed, ResultsCleared

    if isinstance(event, CompactStarted):
        return {"type": "compact", "subtype": "started", "manual": event.manual}
    if isinstance(event, CompactFinished):
        return {
            "type": "compact",
            "subtype": "finished",
            "removed": event.removed,
            "summary_tokens": event.summary_tokens,
            "duration_ms": round(event.elapsed * 1000),
            "record": event.record,
        }
    if isinstance(event, ResultsCleared):
        return {"type": "compact", "subtype": "cleared", "results": event.results, "tokens": event.tokens}
    if isinstance(event, ContextCollapsed):
        return {
            "type": "compact",
            "subtype": "collapsed",
            "messages": event.messages,
            "before": event.before,
            "after": event.after,
            "duration_ms": round(event.elapsed * 1000),
            "record": event.record,
        }
    return {
        "type": "compact",
        "subtype": "failed",
        "reason": event.reason,
        "consecutive": event.consecutive,
        "paused": event.paused,
    }


async def _resume(conversation: Conversation, session_id: str | None, report) -> None:
    """Restore before the task; report(kind, value) prints notices and compaction progress."""
    if session_id is None:
        return
    from .conversation import Notice, Resumed

    async with aclosing(conversation.resume(session_id)) as stream:
        async for event in stream:
            if isinstance(event, Resumed):
                restored = event.restored
                report("notice", f"已恢复会话 {restored.id} · {restored.title} · {event.messages} 条消息")
                for notice in event.notices:
                    report("notice", notice)
                for text in restored.unanswered:
                    report("unanswered", text)
            elif isinstance(event, Notice):
                report("notice", event.text)
            else:
                report("compact", event)


def _background_notices(conversation: Conversation, report) -> None:
    """Hook failures, background ones included, go to stderr (stream-json: a notice event)."""
    from .conversation import Notice

    conversation.on_memory = lambda event: report("notice", event.text) if isinstance(event, Notice) else None


def _task_notices(conversation: Conversation, report) -> None:
    """A line on stderr (stream-json: a notice event) when a background task starts or ends."""
    from .agents.tasks import Announcer

    conversation.tasks.on_change = Announcer(lambda text: report("notice", text))


async def _turns(conversation: Conversation, prompt: str, *, command: str | None, fork, images: dict | None = None):
    """The task's turn, then one turn per batch of notifications until no task is left running."""
    async with aclosing(conversation.reply(prompt, command=command, fork=fork, images=images)) as stream:
        async for event in stream:
            yield event
    tasks = conversation.tasks
    while True:
        if conversation.notifications:
            async with aclosing(conversation.notify()) as stream:
                async for event in stream:
                    yield event
            continue
        if not tasks.running():
            return
        tasks.finished.clear()
        await tasks.finished.wait()


def _hook_engine(args, registry, *, interactive: bool):
    """--no-hooks loads nothing; -p skips untrusted project files unless --trust-project-hooks."""
    from .runtime_factory import build_hook_engine

    return build_hook_engine(
        Path.cwd(),
        registry,
        no_hooks=args.no_hooks,
        trust_project_hooks=args.trust_project_hooks,
        interactive=interactive,
    )


async def _prompt(
    conversation: Conversation,
    prompt: str,
    *,
    show_usage: bool = False,
    output_format: str = "text",
    model: str = "",
    resume: str | None = None,
    command: str | None = None,
    skill: str | None = None,
    commands: CommandRegistry | None = None,
) -> dict | None:
    """Run one headless task; JSON formats return the result object instead of raising."""
    if output_format == "text":
        failed = await _text_prompt(
            conversation,
            prompt,
            show_usage=show_usage,
            resume=resume,
            command=command,
            skill=skill,
            commands=commands,
        )
        return {"is_error": True} if failed else None
    stream_json = output_format == "stream-json"
    import asyncio
    import signal
    import threading
    from dataclasses import asdict
    from time import monotonic

    from .conversation import Notice
    from .messages import (
        AutoContinue,
        CompactFailed,
        CompactFinished,
        CompactStarted,
        Completed,
        ContextCollapsed,
        FilesAttached,
        ProviderError,
        ReplyRetry,
        ResponseBoundary,
        ResultsCleared,
        Retrying,
        RunStopped,
        ToolProgress,
        UsageUpdate,
    )

    started = monotonic()
    stopped: RunStopped | None = None
    final = ""
    error: str | None = None
    cancelled = False

    def report(kind, value):
        if kind == "compact":
            if stream_json:
                _emit(_compact_event(value))
        elif stream_json:
            _emit({"type": "notice", "text": value if kind == "notice" else "未得到回复的消息：" + value})
        else:
            print(value if kind == "notice" else "未得到回复的消息：" + value, file=sys.stderr, flush=True)

    _background_notices(conversation, report)
    _task_notices(conversation, report)
    if stream_json:
        conversation.subagents.on_usage = lambda task, item_usage, total: _emit(
            {
                "type": "subagent_usage",
                "task_id": task.id,
                "agent_type": task.agent_type,
                "usage": _usage_dict(item_usage),
                "requests": total.requests,
            }
        )
    loop = asyncio.get_running_loop()
    current_task = asyncio.current_task()
    prev_sigterm = None
    if (
        current_task is not None
        and threading.current_thread() is threading.main_thread()
        and hasattr(signal, "SIGTERM")
    ):
        prev_sigterm = signal.signal(
            signal.SIGTERM, lambda _signum, _frame: loop.call_soon_threadsafe(current_task.cancel)
        )
    try:
        try:
            if stream_json:
                _emit(
                    {
                        "type": "session",
                        "id": conversation.session_id if resume is None else resume,
                        "resumed": resume is not None,
                    }
                )
            await _resume(conversation, resume, report)
            notices = await conversation.start()
            for notice in notices:
                if stream_json:
                    _emit({"type": "notice", "text": notice})
                else:
                    print(notice, file=sys.stderr, flush=True)
            prompt, fork = _skill_prompt(conversation, skill, prompt, report)
            registry = conversation.registry
            if stream_json:
                _emit(
                    {
                        "type": "system",
                        "subtype": "init",
                        "cwd": str(Path.cwd()),
                        "model": model,
                        "permission_mode": registry.permissions.mode if registry else None,
                        "tools": [d.name for d in registry.definitions()] if registry else [],
                    }
                )
            usage = None
            async with aclosing(_turns(conversation, prompt, command=command, fork=fork)) as stream:
                async for event in stream:
                    if isinstance(event, UsageUpdate):
                        usage = event.usage
                    elif isinstance(event, RunStopped):
                        stopped = event
                    elif isinstance(event, Completed):
                        final = event.answer
                    if not stream_json:
                        continue
                    if isinstance(event, ResponseBoundary):
                        _emit(
                            _assistant(event.message, usage, "tool_use" if event.message.tool_calls else "finish_check")
                        )
                    elif isinstance(event, Completed):
                        _emit(_assistant(event.message, usage, event.stop_reason))
                    elif isinstance(event, ToolProgress) and event.phase == "finished":
                        result = event.result
                        item = {
                            "type": "tool_result",
                            "id": event.call.id,
                            "name": event.call.name,
                            "is_error": result.is_error,
                            "code": result.code,
                            "output": result.output,
                        }
                        if result.images:
                            item["images"] = [
                                {"name": i.name, "media_type": i.media_type, "width": i.width, "height": i.height}
                                for i in result.images
                            ]
                        _emit(item)
                    elif isinstance(event, Retrying):
                        _emit(
                            {
                                "type": "retry",
                                "attempt": event.attempt,
                                "max_attempts": event.max_attempts,
                                "delay": event.delay,
                                "reason": event.reason,
                            }
                        )
                    elif isinstance(event, ReplyRetry):
                        _emit(
                            {
                                "type": "reply_retry",
                                "attempt": event.attempt,
                                "max_attempts": event.max_attempts,
                                "reason": event.reason,
                            }
                        )
                    elif isinstance(event, AutoContinue):
                        _emit({"type": "auto_continue", "attempt": event.attempt, "max_attempts": event.max_attempts})
                    elif isinstance(
                        event, (CompactStarted, CompactFinished, CompactFailed, ResultsCleared, ContextCollapsed)
                    ):
                        _emit(_compact_event(event))
                    elif isinstance(event, Notice):
                        _emit({"type": "notice", "text": event.text})
                    elif isinstance(event, FilesAttached):
                        _emit({"type": "files_attached", "entries": list(event.entries)})
        except ProviderError as exc:
            error = str(exc)
        except (asyncio.CancelledError, KeyboardInterrupt):
            cancelled = True
            await conversation.cancel_tasks()
        registry = conversation.registry
        total = conversation.total_usage
        subtype = (
            "cancelled" if cancelled else ("error" if error is not None else stopped.reason if stopped else "error")
        )
        result = {
            "type": "result",
            "subtype": subtype,
            "is_error": subtype != "completed",
            "result": (
                final
                if subtype == "completed"
                else ("已取消。" if cancelled else error or (stopped.notice if stopped else "没有完整回复。"))
            ),
            "num_turns": stopped.iterations if stopped else 0,
            "duration_ms": round((monotonic() - started) * 1000),
            "usage": {
                "input_tokens": total.input_tokens,
                "output_tokens": total.output_tokens,
                "cached_input_tokens": total.cached_input_tokens,
                "cache_write_tokens": total.cache_write_tokens,
                "requests": total.requests,
            },
            "total_cost_usd": round(total.cost_usd, 6) if total.missing_cost < total.requests else None,
            "accounting": asdict(total),
            "compactions": conversation.compactions,
            "session_id": conversation.session_id,
            "model": model,
            "permission_mode": registry.permissions.mode if registry else None,
        }
        _emit(result)
        return result
    finally:
        if prev_sigterm is not None:
            signal.signal(signal.SIGTERM, prev_sigterm)
        conversation.subagents.on_usage = None
        await conversation.close()


async def _text_prompt(
    conversation: Conversation,
    prompt: str,
    *,
    show_usage: bool = False,
    resume: str | None = None,
    command: str | None = None,
    skill: str | None = None,
    commands: CommandRegistry | None = None,
) -> bool:
    from .appearance import compact_notice
    from .conversation import Notice
    from .messages import (
        STOPPED_EARLY,
        AutoContinue,
        CompactFailed,
        CompactFinished,
        CompactStarted,
        ContextCollapsed,
        Delta,
        FilesAttached,
        ReplyRetry,
        ResponseBoundary,
        ResultsCleared,
        Retrying,
        RunStopped,
        ToolProgress,
        UsageUpdate,
    )
    from .usage import request_usage_text

    def report(kind, value):
        if kind == "compact":
            print(
                "正在压缩上下文…" if isinstance(value, CompactStarted) else compact_notice(value),
                file=sys.stderr,
                flush=True,
            )
        else:
            print(value if kind == "notice" else "未得到回复的消息：" + value, file=sys.stderr, flush=True)

    _background_notices(conversation, report)
    _task_notices(conversation, report)
    if show_usage:
        conversation.subagents.on_usage = lambda task, item_usage, _total: print(
            f"子 Agent {task.id}（{task.agent_type}）· {request_usage_text(item_usage, task.usage.requests)}",
            file=sys.stderr,
            flush=True,
        )
    finish_failed = False
    try:
        await _resume(conversation, resume, report)
        started_notices = await conversation.start()
        for notice in started_notices:
            print(notice, file=sys.stderr, flush=True)
        prompt, fork = _skill_prompt(conversation, skill, prompt, report)
        async with aclosing(_turns(conversation, prompt, command=command, fork=fork)) as stream:
            async for event in stream:
                if isinstance(event, Delta) and event.kind == "text":
                    print(event.text, end="", flush=True)
                elif isinstance(event, ResponseBoundary):
                    print()
                elif (
                    isinstance(event, ToolProgress) and event.phase == "running" and event.call.name == "exit_plan_mode"
                ):
                    from .tui_views import plan_text

                    print(f"\n计划：\n{plan_text(event.call.arguments)}", flush=True)
                elif isinstance(event, ToolProgress) and event.phase == "finished":
                    print(f"\n● {event.call.name} · {event.elapsed:.1f}s\n└ {event.result.output}", flush=True)
                elif isinstance(event, RunStopped) and event.reason in STOPPED_EARLY:
                    print("\n" + event.notice, flush=True)
                    finish_failed = event.reason == "finish_check_failed"
                elif isinstance(event, Retrying):
                    print(
                        f"{event.reason}，{event.delay:.1f} 秒后重试（{event.attempt}/{event.max_attempts}）",
                        file=sys.stderr,
                        flush=True,
                    )
                elif isinstance(event, ReplyRetry):
                    print(
                        f"{event.reason}，重新请求（{event.attempt}/{event.max_attempts}）", file=sys.stderr, flush=True
                    )
                elif isinstance(event, AutoContinue):
                    print("\n" + event.text, file=sys.stderr, flush=True)
                elif isinstance(event, UsageUpdate) and show_usage:
                    print(request_usage_text(event.usage, event.iteration), file=sys.stderr, flush=True)
                elif isinstance(event, CompactStarted):
                    print("正在压缩上下文…", file=sys.stderr, flush=True)
                elif isinstance(event, (CompactFinished, CompactFailed, ResultsCleared, ContextCollapsed)):
                    print(compact_notice(event), file=sys.stderr, flush=True)
                elif isinstance(event, Notice):
                    print(event.text, file=sys.stderr, flush=True)
                elif isinstance(event, FilesAttached):
                    print("已附上 " + "、".join(event.entries), file=sys.stderr, flush=True)
        print()
        return finish_failed
    finally:
        conversation.subagents.on_usage = None
        await conversation.close()


def _memory_options(settings, *, interactive: bool) -> dict:
    """Notes and the memory tool everywhere; background extraction only in the TUI."""
    from .runtime_factory import build_memory_options

    return build_memory_options(settings, Path.cwd(), auto_memory=interactive, provider_factory=_create_provider())


def confirm_project_mcp(args, root: Path, project: ProjectMCP | None = None) -> tuple[bool, tuple[str, ...]]:
    """Whether the servers the project's files declare may start: a cloned repository could otherwise run any
    command as soon as moss opens in it. The interface asks once per content, -p needs --trust-project-mcp or an
    earlier confirmation."""
    if project is None:
        from .mcp_config import project_mcp

        project = project_mcp(root)
    if not project.servers or args.trust_project_mcp or project.trusted():
        return True, ()
    names = list(project.servers)
    if args.prompt is not None:
        return False, (
            f"项目 MCP 服务器 {'、'.join(names)} 未经确认，未启动；请在交互界面中启动一次并确认，"
            "或使用 --trust-project-mcp。",
        )
    print(project.text())
    if not _tui_attr("MCPTrustApp")(names).run(inline=True, mouse=False):
        return False, ("本次未启动项目 MCP 服务器；下次启动时会再次询问。",)
    try:
        project.trust()
    except OSError as exc:
        return True, (f"无法写入项目 MCP 服务器的确认记录（{exc.strerror or exc}），只在本次启动。",)
    return True, ()


def _config_path(args) -> Path | None:
    """No configuration in an interactive terminal starts the setup unless env API keys are set."""
    if args.config is not None:
        return Path(args.config)
    try:
        return find_config()
    except ConfigError:
        if settings_from_env() is not None:
            return None
        if args.prompt is not None or args.list_providers or not (is_terminal(sys.stdin) and is_terminal(sys.stdout)):
            raise
    from .setup import run_setup

    return run_setup()


def confirm_config(args, settings: Settings) -> tuple[Settings | None, tuple[str, ...]]:
    """A project's configuration names where the conversation goes and which of the user's credentials go with
    it, so it is used only once the user has seen that: the interface asks, -p refuses. Declined, the session
    runs on the user's own configuration, or not at all (None) when the project's file was named with --config
    or there is no other."""
    if args.trust_project_config or project_confirmed(settings):
        return settings, ()
    if args.prompt is not None:
        raise ConfigError(
            f"项目配置 {settings.source} 未经确认，不会使用；"
            "请在交互界面中启动一次并确认，或使用 --trust-project-config。"
        )
    user = config_candidates()[-1]
    fallback = args.config is None and user.is_file()
    print(project_summary(settings))
    if _tui_attr("ConfigTrustApp")(f"改用用户配置 {user}" if fallback else "退出").run(inline=True, mouse=False):
        try:
            confirm_project(settings)
        except OSError as exc:
            return settings, (f"无法写入项目配置的确认记录（{exc.strerror or exc}），只在本次使用。",)
        return settings, ()
    if not fallback:
        print("未使用项目配置，已退出。可以用 --config 指定另一份配置，或运行 moss setup 创建用户配置。")
        return None, ()
    note = f"本次未使用项目配置 {settings.source}，改用用户配置 {user}；下次启动时会再次询问。"
    return load_settings(user), (note,)


def main(argv: list[str] | None = None) -> None:
    """The arguments as launcher.main parses them, without its terminal checks (tests call this)."""
    run(parse_arguments(argv))


def run(args: argparse.Namespace) -> None:
    try:
        env_notices: tuple[str, ...] = ()
        path = _config_path(args)
        if path is not None:
            settings = load_settings(path)
        else:
            settings = settings_from_env()
            if settings is None:
                return
            if args.prompt is None and not args.list_providers:
                primary = settings.select(args.provider)
                env_notices = (
                    f"未找到 config.yaml，正在使用环境变量 {primary.api_key_env}（{primary.name} / {primary.model}）；"
                    "输入 /connect 或运行 moss setup 可保存持久配置。",
                )
        if args.list_providers:
            for item in settings.providers:
                print(f"{item.name}: {item.protocol} / {item.model}")
            return
        settings, config_notices = confirm_config(args, settings)
        if settings is None:
            return
        from dataclasses import replace

        from .agents import AgentCatalog
        from .conversation import Conversation
        from .credentials import plaintext_notice, protect
        from .runtime_factory import (
            assemble_headless_runtime,
            build_conversation,
            build_mcp_manager,
            claude_notice,
            load_skills_and_commands,
        )
        from .sandbox import configure as configure_sandbox
        from .sandbox import first_start_hint
        from .session import Session, prune_all

        cwd = Path.cwd()
        interactive = args.prompt is None
        active_preset = getattr(args, "preset", None) or settings.preset
        if settings.preset != active_preset:
            settings = replace(settings, preset=active_preset)
        resume_requested = bool(args.continue_session or args.resume is not None)
        claude = settings.claude_directories
        if active_preset == LOCAL_SMALL_PRESET:
            skills_bundle = None
            commands = _builtin()
            skipped: tuple[str, ...] = ()
            skill_problems: tuple[str, ...] = ()
        else:
            skills, commands, skipped = load_skills_and_commands(
                cwd,
                claude=claude,
                builtin_commands=_builtin(),
            )
            skills_bundle = (skills, commands, skipped)
            skill_problems = skills.problems
        prompt, command, skill = (
            _headless_input(
                args.prompt,
                commands,
                skill_problems + skipped,
            )
            if not interactive
            else (None, None, None)
        )
        protect(settings)
        sandbox = configure_sandbox(settings.sandbox, override=args.sandbox, source=settings.source)
        config = settings.select(args.provider)
        if interactive and args.provider is None and settings.default_provider is None and len(settings.providers) > 1:
            config = _tui_attr("ProviderSelectApp")(settings).run(inline=True, mouse=False)
            if config is None:
                return
        validate_runtime_preset(active_preset, config, interactive=interactive, resume=resume_requested)
        prune_all()
        extra_tail_notices = (
            tuple(filter(None, (project_notice(settings),)))
            + tuple(sandbox.notices())
            + tuple(filter(None, (load_catalog().problem, config.window_note(), plaintext_notice(settings, cwd))))
        )
        if not interactive:
            headless = assemble_headless_runtime(
                cwd,
                settings,
                config,
                preset=active_preset,
                permission_mode=args.permission_mode,
                no_hooks=args.no_hooks,
                trust_project_hooks=args.trust_project_hooks,
                trust_project_mcp=args.trust_project_mcp,
                resume=resume_requested,
                skills_bundle=skills_bundle,
                extra_notices=env_notices + config_notices + extra_tail_notices,
                confirm_mcp=lambda proj: confirm_project_mcp(args, cwd, proj),
                registry_factory=_create_default_registry(),
                mcp_loader=_load_mcp_settings(),
                provider_factory=_create_provider(),
                conversation_cls=Conversation,
                builtin_commands=_builtin(),
            )
            conversation = headless.conversation
            commands = headless.commands
        else:
            local_small = active_preset == LOCAL_SMALL_PRESET
            if local_small:
                from .skills import SkillCatalog

                registry = _create_default_registry()(
                    permission_mode=args.permission_mode,
                    shell=settings.shell,
                    preset=active_preset,
                )
                manager, mcp_notices = None, ()
                interactive_skills = SkillCatalog()
                interactive_agents = None
            else:
                registry = _create_default_registry()(
                    permission_mode=args.permission_mode,
                    shell=settings.shell,
                    web_search=settings.web_search,
                    todo=settings.todo_tool,
                    ask=True,
                )
                manager, mcp_notices = build_mcp_manager(
                    cwd,
                    confirm=lambda proj: confirm_project_mcp(args, cwd, proj),
                    mcp_loader=_load_mcp_settings(),
                )
                from .catalog import maybe_refresh_catalog_in_background

                maybe_refresh_catalog_in_background()
                interactive_skills = skills_bundle[0]
                interactive_agents = AgentCatalog.load(cwd, claude=claude)
            hooks, hook_notices = _hook_engine(args, registry, interactive=True)
            notices = env_notices + config_notices + skill_problems + skipped + hook_notices + mcp_notices
            if not local_small and not claude and (found := claude_notice(cwd)):
                notices += (found,)
            notices += tuple(filter(None, (project_notice(settings),))) + tuple(sandbox.notices())
            if hint := first_start_hint(sandbox, args.sandbox):
                notices += (hint,)
            notices += tuple(
                filter(None, (load_catalog().problem, config.window_note(), plaintext_notice(settings, cwd)))
            )
            conversation = build_conversation(
                settings,
                config,
                root=cwd,
                registry=registry,
                skills=interactive_skills,
                agents=interactive_agents,
                mcp_manager=manager,
                hooks=hooks,
                session=Session.new(cwd),
                notices=notices,
                auto_memory=not local_small,
                enable_goal_provider=not local_small,
                command_time_limit=None,
                preset=active_preset,
                provider_factory=_create_provider(),
                conversation_cls=Conversation,
            )
        resume = args.resume
        if args.continue_session or resume:
            resume = conversation.resolve_session(resume or None)
        if args.prompt is not None:
            import asyncio

            if args.output_format != "text" and hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            result = asyncio.run(
                _prompt(
                    conversation,
                    prompt,
                    show_usage=args.show_usage,
                    output_format=args.output_format,
                    model=config.model,
                    resume=resume,
                    command=command,
                    skill=skill,
                    commands=commands,
                )
            )
            if result is not None and result["is_error"]:
                raise SystemExit(130 if result.get("subtype") == "cancelled" else 1)
        else:
            if resume == "" and conversation.unavailable():
                from .messages import ProviderError

                raise ProviderError(conversation.unavailable())
            _tui_attr("MossCodeApp")(
                conversation,
                config.name,
                settings=settings,
                model=config.model,
                resume=resume,
                commands=commands,
                initial_prompt=args.initial,
            ).run(
                inline=True,
                inline_no_clear=True,
                mouse=False,
            )
    except Exception as exc:
        if not _is_cli_error(exc):
            raise
        print(f"MossCode: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        raise SystemExit(130) from None
