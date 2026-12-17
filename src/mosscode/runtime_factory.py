"""Shared workspace extension and Conversation assembly for CLI, TUI, ACP and local evaluations."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .agents import AgentCatalog
from .builtin_commands import BUILTIN
from .catalog import load_catalog, lookup
from .commands import CommandRegistry
from .config import (
    DEFAULT_RUNTIME_PRESET,
    LOCAL_SMALL_PRESET,
    OUTPUT_CAP,
    ConfigError,
    ProviderConfig,
    Settings,
    catalog_window,
    normalize_model_id,
    refreshed,
    validate_runtime_preset,
)
from .conversation import Conversation
from .hooks import HookEngine
from .mcp_config import MCPConfigError, MCPSettings, ProjectMCP, ServerConfig, load_mcp_settings, project_mcp
from .memory import MemoryStore
from .permissions import PermissionPolicy
from .providers import create_provider, serialize_tools
from .session import Session
from .skills import SkillCatalog
from .tools import create_default_registry
from .tools.background import HEADLESS_TIME_LIMIT
from .tools.base import ToolRegistry

if TYPE_CHECKING:
    from .mcp_client import MCPManager

UNTRUSTED_MCP_HINT = (
    "项目 MCP 服务器 {names} 未经确认，未启动；请在交互界面中启动一次并确认，或使用 --trust-project-mcp。"
)
UNTRUSTED_HOOK_HINT = (
    "项目 Hook 文件 {path} 未经确认，未启用；请在交互界面中启动一次并确认，或使用 --trust-project-hooks。"
)


@dataclass(frozen=True)
class WorkspaceComponents:
    """Assembled workspace extensions and tool runtime for one session."""

    skills: SkillCatalog
    commands: CommandRegistry
    skipped_commands: tuple[str, ...]
    agents: AgentCatalog
    registry: ToolRegistry
    mcp_manager: MCPManager | None
    hooks: HookEngine
    notices: tuple[str, ...]


@dataclass(frozen=True)
class RuntimeContractDigest:
    """Deterministic fingerprint of the assembled toolset, system prompt and context budget."""

    preset: str
    protocol: str
    tool_names: tuple[str, ...]
    tool_schema_sha256: str
    tool_schema_bytes: int
    system_prompt_sha256: str
    effective_window: int
    window_threshold: int
    max_output_tokens: int
    compact_mode: bool


@dataclass(frozen=True)
class HeadlessRuntime:
    """Shared headless runtime assembled identically for `moss -p` and isolated evaluation runs."""

    preset: str
    settings: Settings
    provider_config: ProviderConfig
    skills: SkillCatalog
    commands: CommandRegistry
    skipped_commands: tuple[str, ...]
    agents: AgentCatalog | None
    registry: ToolRegistry
    mcp_manager: MCPManager | None
    hooks: HookEngine | None
    conversation: Conversation
    notices: tuple[str, ...]


def runtime_contract_digest(
    conversation: Conversation,
    provider_config: ProviderConfig,
) -> RuntimeContractDigest:
    """Compute the wire tool schema and system prompt digests for an assembled Conversation."""
    definitions = conversation.offered_definitions()
    wire_tools = serialize_tools(definitions, provider_config.protocol)
    compact = json.dumps(wire_tools, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    canonical = json.dumps(wire_tools, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    prompt = conversation.composed_system_prompt().encode("utf-8")
    budget = conversation.budget
    return RuntimeContractDigest(
        preset=conversation.preset,
        protocol=provider_config.protocol,
        tool_names=tuple(item.name for item in definitions),
        tool_schema_sha256=hashlib.sha256(canonical).hexdigest(),
        tool_schema_bytes=len(compact),
        system_prompt_sha256=hashlib.sha256(prompt).hexdigest(),
        effective_window=budget.window,
        window_threshold=budget.window_threshold,
        max_output_tokens=budget.max_output_tokens,
        compact_mode=budget.compact_mode,
    )


def isolated_eval_settings(
    settings: Settings,
    *,
    preset: str | None = None,
    offline: bool = False,
) -> Settings:
    """Strip host persistence, user memory, untrusted directories and optional web search for isolated evaluation."""
    active_preset = preset or settings.preset
    local_small = active_preset == LOCAL_SMALL_PRESET
    return replace(
        settings,
        preset=active_preset,
        persist_sessions=False,
        memory=False,
        auto_memory=False,
        memory_provider=None,
        goal_provider=None,
        claude_directories=False,
        web_search=None if (offline or local_small) else settings.web_search,
        command_max_background=0 if local_small else settings.command_max_background,
        command_auto_background=0.0 if local_small else settings.command_auto_background,
        todo_tool=False if local_small else settings.todo_tool,
    )


def with_model(config: ProviderConfig, model: str, *, home: Path | None = None) -> ProviderConfig:
    """Clone a ProviderConfig with an overridden model name, re-enriching catalog metadata."""
    cleaned = normalize_model_id(model, preset=config.preset, base_url=config.base_url)
    if not cleaned:
        raise ConfigError("Provider 的 model 必须是非空字符串。")
    alias = config.catalog_model if cleaned == config.model else None
    catalog = load_catalog(home)
    info = lookup(cleaned, base_url=config.base_url, protocol=config.protocol, alias=alias, catalog=catalog)
    from_cat = set(config.from_catalog)
    filled: list[str] = []

    if "max_output_tokens" in from_cat or (
        config.catalog is None and config.max_output_tokens == ProviderConfig.max_output_tokens
    ):
        if info is not None and info.max_output_tokens:
            max_output_tokens = min(info.max_output_tokens, OUTPUT_CAP)
            filled.append("max_output_tokens")
        else:
            max_output_tokens = ProviderConfig.max_output_tokens
    else:
        max_output_tokens = config.max_output_tokens

    if isinstance(config.thinking, dict) and config.thinking.get("type") == "enabled":
        budget_tokens = config.thinking.get("budget_tokens", 0)
        if isinstance(budget_tokens, int) and budget_tokens >= max_output_tokens:
            max_output_tokens = max(config.max_output_tokens, budget_tokens + 1024)

    if config.context_window is None or "context_window" in from_cat:
        window = catalog_window(info, max_output_tokens) if info is not None else None
        context_window = window
        if window is not None:
            filled.append("context_window")
    else:
        context_window = config.context_window

    if config.images is None or "images" in from_cat:
        images = info.vision if (info is not None and info.vision is not None) else None
        if images is not None:
            filled.append("images")
    else:
        images = config.images

    explicit_limits: tuple[str, ...] | None = None
    if config.explicit_limits is not None:
        kept: list[str] = []
        if "context_window" in config.explicit_limits and "context_window" not in filled and context_window is not None:
            kept.append("context_window")
        if "max_output_tokens" in config.explicit_limits and "max_output_tokens" not in filled:
            kept.append("max_output_tokens")
        explicit_limits = tuple(kept)

    updated = replace(
        config,
        model=cleaned,
        max_output_tokens=max_output_tokens,
        context_window=context_window,
        images=images,
        catalog_model=alias,
        catalog=info,
        from_catalog=tuple(filled),
        explicit_limits=explicit_limits,
    )
    problem = updated.budget().problem()
    if problem:
        raise ConfigError(f"Provider {updated.name}：{problem}")
    return updated


def claude_notice(root: Path) -> str | None:
    """Definitions written for Claude Code in the project that stay unread while claude_directories is off."""
    agents = sum(1 for path in (root / ".claude" / "agents").glob("*.md") if path.is_file())
    skills = sum(1 for path in (root / ".claude" / "skills").glob("*/SKILL.md") if path.is_file())
    found = "、".join(
        part for part in (f"{agents} 个子 Agent" if agents else "", f"{skills} 个 Skill" if skills else "") if part
    )
    if not found:
        return None
    return f"发现 .claude 中的 {found}，在 config.yaml 中设置 claude_directories: true 即可使用。"


def load_skills_and_commands(
    root: Path,
    *,
    claude: bool = False,
    home: Path | None = None,
    builtin_commands: CommandRegistry = BUILTIN,
) -> tuple[SkillCatalog, CommandRegistry, tuple[str, ...]]:
    """Load skill definitions and bind them to a fresh command registry."""
    skills = SkillCatalog.load(
        root,
        home,
        reserved=builtin_commands.names(),
        claude=claude,
    )
    commands, skipped = builtin_commands.with_skills(skills)
    return skills, commands, skipped


def build_hook_engine(
    root: Path,
    registry: ToolRegistry,
    *,
    home: Path | None = None,
    no_hooks: bool = False,
    trust_project_hooks: bool = False,
    interactive: bool = False,
    untrusted_hint: str = UNTRUSTED_HOOK_HINT,
) -> tuple[HookEngine, tuple[str, ...]]:
    """Construct the HookEngine and gather configuration/untrusted hook notices."""
    exec_tool = registry.get("execute_command")
    engine = HookEngine(
        root,
        home=home,
        shell=getattr(exec_tool, "shell", None),
        enabled=not no_hooks,
        trust_project=trust_project_hooks,
    )
    notices = list(engine.problems)
    if not interactive:
        notices.extend(untrusted_hint.format(path=file.path) for file in engine.untrusted)
    return engine, tuple(notices)


def build_mcp_manager(
    root: Path,
    *,
    home: Path | None = None,
    trust_project_mcp: bool = False,
    project: ProjectMCP | None = None,
    confirm: Callable[[ProjectMCP], tuple[bool, Sequence[str]]] | None = None,
    extra_servers: Mapping[str, ServerConfig] | None = None,
    extra_notices: Sequence[str] = (),
    mcp_loader: Callable[..., MCPSettings] = load_mcp_settings,
    catch_config_error: bool = False,
    merge_mcp_notices: bool = False,
    untrusted_hint: str = UNTRUSTED_MCP_HINT,
) -> tuple[MCPManager | None, tuple[str, ...]]:
    """Load MCP settings (with optional client overrides) and build MCPManager when servers or notices exist."""
    user_mcp_path = home / ".mosscode" / "mcp.yaml" if home is not None else None
    mcp_notices: list[str] = []
    try:
        proj_mcp = project if project is not None else project_mcp(root, user_path=user_mcp_path)
        if confirm is not None:
            use_proj, confirmed_notices = confirm(proj_mcp)
            mcp_notices.extend(confirmed_notices)
        else:
            use_proj = not proj_mcp.servers or trust_project_mcp or proj_mcp.trusted(home)
            if proj_mcp.servers and not use_proj:
                mcp_notices.append(untrusted_hint.format(names="、".join(proj_mcp.servers)))
        load_kwargs: dict[str, Any] = {
            "project": proj_mcp if use_proj else False,
        }
        if user_mcp_path is not None:
            load_kwargs["user_path"] = user_mcp_path
        base_mcp = mcp_loader(root, **load_kwargs)
    except MCPConfigError as exc:
        if not catch_config_error:
            raise
        mcp_notices = [str(exc)]
        base_mcp = MCPSettings()

    if merge_mcp_notices or extra_servers or extra_notices:
        merged_by_name = {srv.name: srv for srv in base_mcp.servers}
        if extra_servers:
            merged_by_name.update(extra_servers)
        mcp_settings = MCPSettings(
            servers=tuple(merged_by_name.values()),
            notices=(*base_mcp.notices, *mcp_notices, *extra_notices),
        )
        if not (mcp_settings.servers or mcp_settings.notices):
            return None, ()
        from .mcp_client import MCPManager

        return MCPManager(root, mcp_settings), ()

    if not (base_mcp.servers or base_mcp.notices):
        return None, tuple(mcp_notices)
    from .mcp_client import MCPManager

    return MCPManager(root, base_mcp), tuple(mcp_notices)


def build_memory_options(
    settings: Settings,
    root: Path,
    *,
    home: Path | None = None,
    auto_memory: bool = False,
    provider_factory: Callable[[ProviderConfig], Any] = create_provider,
) -> dict[str, Any]:
    """Build Conversation keyword arguments for user/project memory and optional background extraction."""
    if not settings.memory:
        return {}
    store = MemoryStore.for_project(root, home=home) if home is not None else MemoryStore.for_project(root)
    options: dict[str, Any] = {
        "memory": store,
        "auto_memory": auto_memory and settings.auto_memory,
    }
    if options["auto_memory"] and settings.memory_provider:
        selected = settings.select(settings.memory_provider)
        options["memory_provider"] = provider_factory(refreshed(selected, home=home) if home is not None else selected)
    return options


def assemble_workspace_extensions(
    root: Path,
    settings: Settings,
    *,
    home: Path | None = None,
    permissions: PermissionPolicy | None = None,
    permission_mode: str | None = None,
    ask: bool = True,
    no_hooks: bool = False,
    interactive_hooks: bool = False,
    trust_project_mcp: bool = False,
    trust_project_hooks: bool = False,
    skills_bundle: tuple[SkillCatalog, CommandRegistry, tuple[str, ...]] | None = None,
    extra_mcp_servers: Mapping[str, ServerConfig] | None = None,
    extra_mcp_notices: Sequence[str] = (),
    catch_mcp_config_error: bool = False,
    merge_mcp_notices: bool = False,
    registry_factory: Callable[..., ToolRegistry] = create_default_registry,
    mcp_loader: Callable[..., MCPSettings] = load_mcp_settings,
    builtin_commands: CommandRegistry = BUILTIN,
    untrusted_mcp_hint: str = UNTRUSTED_MCP_HINT,
    untrusted_hook_hint: str = UNTRUSTED_HOOK_HINT,
) -> WorkspaceComponents:
    """Assemble skills, commands, agents, tool registry, MCP manager and hooks for a workspace."""
    claude = settings.claude_directories
    skills, commands, skipped = skills_bundle or load_skills_and_commands(
        root,
        claude=claude,
        home=home,
        builtin_commands=builtin_commands,
    )
    reg_kwargs: dict[str, Any] = {
        "shell": settings.shell,
        "web_search": settings.web_search,
        "todo": settings.todo_tool,
        "ask": ask,
    }
    if permissions is not None:
        reg_kwargs["root"] = root
        reg_kwargs["permissions"] = permissions
    else:
        if root != Path.cwd():
            reg_kwargs["root"] = root
        reg_kwargs["permission_mode"] = permission_mode
    if settings.preset != DEFAULT_RUNTIME_PRESET:
        reg_kwargs["preset"] = settings.preset
    registry = registry_factory(**reg_kwargs)
    mcp_manager, mcp_notices = build_mcp_manager(
        root,
        home=home,
        trust_project_mcp=trust_project_mcp,
        extra_servers=extra_mcp_servers,
        extra_notices=extra_mcp_notices,
        mcp_loader=mcp_loader,
        catch_config_error=catch_mcp_config_error,
        merge_mcp_notices=merge_mcp_notices,
        untrusted_hint=untrusted_mcp_hint,
    )
    hooks, hook_notices = build_hook_engine(
        root,
        registry,
        home=home,
        no_hooks=no_hooks,
        trust_project_hooks=trust_project_hooks,
        interactive=interactive_hooks,
        untrusted_hint=untrusted_hook_hint,
    )
    agents = AgentCatalog.load(root, home, claude=claude)
    notices = skills.problems + skipped + hook_notices + mcp_notices
    return WorkspaceComponents(
        skills=skills,
        commands=commands,
        skipped_commands=skipped,
        agents=agents,
        registry=registry,
        mcp_manager=mcp_manager,
        hooks=hooks,
        notices=notices,
    )


def build_conversation(
    settings: Settings,
    provider_config: ProviderConfig,
    *,
    root: Path,
    registry: ToolRegistry,
    skills: SkillCatalog,
    agents: AgentCatalog | None = None,
    mcp_manager: MCPManager | None = None,
    hooks: HookEngine | None = None,
    session: Session | None = None,
    home: Path | None = None,
    notices: Sequence[str] = (),
    auto_memory: bool = False,
    enable_goal_provider: bool = True,
    command_time_limit: float | None = None,
    context_ceiling: Path | None = None,
    preset: str | None = None,
    isolated: bool = False,
    provider: Any | None = None,
    goal_provider: Any | None = None,
    provider_factory: Callable[[ProviderConfig], Any] = create_provider,
    conversation_cls: Callable[..., Conversation] = Conversation,
) -> Conversation:
    """Build a Conversation from Settings and workspace runtime components."""
    active_preset = preset or settings.preset
    local_small = active_preset == LOCAL_SMALL_PRESET
    active_provider = provider if provider is not None else provider_factory(provider_config)
    resolved_goal_provider = None if local_small else goal_provider
    if not local_small and resolved_goal_provider is None and enable_goal_provider and settings.goal_provider:
        selected_goal = settings.select(settings.goal_provider)
        resolved_goal_provider = provider_factory(
            refreshed(selected_goal, home=home) if home is not None else selected_goal
        )
    if local_small:
        resolved_agents: AgentCatalog | None = None
    else:
        resolved_agents = (
            agents if agents is not None else AgentCatalog.load(root, home, claude=settings.claude_directories)
        )
    resolved_session = (
        None
        if (local_small and not settings.persist_sessions and session is None)
        else (session if session is not None else Session.new(root, home=home))
    )
    memory_opts = (
        {}
        if local_small
        else build_memory_options(
            settings,
            root,
            home=home,
            auto_memory=auto_memory,
            provider_factory=provider_factory,
        )
    )
    extra_kwargs: dict[str, Any] = {}
    if home is not None:
        extra_kwargs["instructions_home"] = home
        extra_kwargs["sessions_home"] = home
    if command_time_limit is not None:
        extra_kwargs["command_time_limit"] = command_time_limit
    if context_ceiling is not None:
        extra_kwargs["context_ceiling"] = context_ceiling
    if active_preset != DEFAULT_RUNTIME_PRESET:
        extra_kwargs["preset"] = active_preset

    return conversation_cls(
        active_provider,
        settings.system_prompt,
        registry,
        mcp_manager=None if local_small else mcp_manager,
        max_iterations=settings.max_iterations,
        run_budget=settings.run_budget,
        context_root=root,
        budget=provider_config.budget(),
        session=resolved_session,
        auto_compact=settings.auto_compact,
        context_collapse=settings.context_collapse,
        notices=tuple(notices),
        persist=False if isolated else settings.persist_sessions,
        skills=SkillCatalog() if local_small else skills,
        provider_configs=() if isolated else settings.providers,
        provider_factory=provider_factory,
        provider_info=(provider_config.name, provider_config.protocol, provider_config.model),
        hooks=hooks,
        agents=resolved_agents,
        agent_auto_background=settings.agent_auto_background,
        agent_max_background=settings.agent_max_background,
        command_max_background=0 if local_small else settings.command_max_background,
        command_auto_background=0.0 if local_small else settings.command_auto_background,
        worktree_links=settings.worktree_links,
        worktree_stale_hours=settings.worktree_stale_hours,
        goal_max_turns=settings.goal_max_turns,
        goal_provider=resolved_goal_provider,
        **extra_kwargs,
        **memory_opts,
    )


def assemble_headless_runtime(
    root: Path,
    settings: Settings,
    provider_config: ProviderConfig,
    *,
    preset: str | None = None,
    home: Path | None = None,
    permission_mode: str | None = None,
    load_permissions: bool = True,
    no_hooks: bool = False,
    trust_project_hooks: bool = False,
    trust_project_mcp: bool = False,
    enable_mcp: bool = True,
    web_tools: bool = True,
    isolated: bool = False,
    resume: bool = False,
    skills_bundle: tuple[SkillCatalog, CommandRegistry, tuple[str, ...]] | None = None,
    hooks_override: HookEngine | None = None,
    extra_notices: Sequence[str] = (),
    confirm_mcp: Callable[[ProjectMCP], tuple[bool, Sequence[str]]] | None = None,
    registry_factory: Callable[..., ToolRegistry] = create_default_registry,
    mcp_loader: Callable[..., MCPSettings] = load_mcp_settings,
    provider_factory: Callable[[ProviderConfig], Any] = create_provider,
    conversation_cls: Callable[..., Conversation] = Conversation,
    builtin_commands: CommandRegistry = BUILTIN,
) -> HeadlessRuntime:
    """Shared assembly entrypoint for headless `moss -p` and isolated evaluation runs."""
    active_preset = validate_runtime_preset(
        preset or settings.preset,
        provider_config,
        interactive=False,
        resume=resume,
    )
    effective_settings = (
        isolated_eval_settings(settings, preset=active_preset, offline=not web_tools)
        if isolated
        else (settings if settings.preset == active_preset else replace(settings, preset=active_preset))
    )
    local_small = active_preset == LOCAL_SMALL_PRESET
    claude = effective_settings.claude_directories
    if local_small:
        skills, commands, skipped = SkillCatalog(), builtin_commands, ()
    else:
        skills, commands, skipped = skills_bundle or load_skills_and_commands(
            root,
            claude=claude,
            home=home,
            builtin_commands=builtin_commands,
        )

    reg_kwargs: dict[str, Any] = {
        "permission_mode": permission_mode,
        "shell": effective_settings.shell,
        "web_search": effective_settings.web_search,
        "todo": effective_settings.todo_tool,
        "ask": False,
    }
    if root != Path.cwd():
        reg_kwargs["root"] = root
    if not load_permissions:
        reg_kwargs["load_permissions"] = False
    if active_preset != DEFAULT_RUNTIME_PRESET:
        reg_kwargs["preset"] = active_preset
    if not web_tools and not local_small:
        reg_kwargs["web"] = False
    registry = registry_factory(**reg_kwargs)

    if local_small or not enable_mcp:
        mcp_manager, mcp_notices = None, ()
    else:
        mcp_manager, mcp_notices = build_mcp_manager(
            root,
            home=home,
            trust_project_mcp=trust_project_mcp,
            confirm=confirm_mcp,
            mcp_loader=mcp_loader,
        )

    if hooks_override is not None:
        hooks = hooks_override
        registry.hooks = hooks
        hook_notices: tuple[str, ...] = ()
    elif isolated and no_hooks:
        hooks, hook_notices = None, ()
    else:
        hooks, hook_notices = build_hook_engine(
            root,
            registry,
            home=home,
            no_hooks=no_hooks,
            trust_project_hooks=trust_project_hooks,
            interactive=False,
        )

    agents = None if local_small else AgentCatalog.load(root, home, claude=claude)
    notices = tuple(extra_notices) + skills.problems + skipped + hook_notices + mcp_notices
    session = None if isolated else Session.new(root, home=home)
    conversation = build_conversation(
        effective_settings,
        provider_config,
        root=root,
        registry=registry,
        skills=skills,
        agents=agents,
        mcp_manager=mcp_manager,
        hooks=hooks,
        session=session,
        home=home,
        notices=notices,
        auto_memory=False,
        enable_goal_provider=False,
        command_time_limit=HEADLESS_TIME_LIMIT,
        context_ceiling=root if isolated else None,
        preset=active_preset,
        isolated=isolated,
        provider_factory=provider_factory,
        conversation_cls=conversation_cls,
    )
    return HeadlessRuntime(
        preset=active_preset,
        settings=effective_settings,
        provider_config=provider_config,
        skills=skills,
        commands=commands,
        skipped_commands=skipped,
        agents=agents,
        registry=registry,
        mcp_manager=mcp_manager,
        hooks=hooks,
        conversation=conversation,
        notices=notices,
    )
