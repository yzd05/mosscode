"""Unified searchable /model picker with favorites, recents, and one-key default persistence."""

from __future__ import annotations

import asyncio
import os
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path

from filelock import Timeout as FileLockTimeout
from rich.text import Text
from textual.widgets import Input, OptionList, Static

from .appearance import MUTED_COLOR, PARAMETER_COLOR
from .builtin_cmds.common import choice_row
from .builtin_cmds.runtime import _sibling_models
from .config import (
    ConfigError,
    ProviderConfig,
    Settings,
    is_project_file,
    load_settings,
    provider_display_name,
)
from .credentials import protect_providers
from .follow import SOURCES as FOLLOWED
from .messages import ProviderError
from .model_discovery import (
    LiveModelCacheStore,
    ModelPrefs,
    ModelPrefsStore,
    fuzzy_score,
    model_key,
    probe_configured_provider_models,
    set_default_model,
)
from .reasoning import LEVELS as THINKING_LEVELS
from .reasoning import Unsupported, supports_thinking, thinking_options
from .runtime_factory import with_model

MODEL_PICKER_HELP = "Enter 切换 · Ctrl+F 收藏 · Ctrl+D 默认 · Ctrl+R 刷新 · Ctrl+N 新增 · Esc 关闭"
DEFAULT_PANEL_HELP = "↑↓ 选择 · Enter 确认 · Esc 关闭"


class _UnconfiguredProvider:
    """Fail-closed placeholder installed when all configured providers are deleted."""

    def __init__(self) -> None:
        self.thinking: str | None = None

    async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
        raise ProviderError("尚未配置模型提供方，请输入 /connect 或运行 moss setup 完成配置。")
        yield

    async def close(self) -> None:
        return


@dataclass(frozen=True)
class ModelChoice:
    """One selectable provider/model row in the unified model picker."""

    provider_name: str
    model: str
    override: str | None
    display_name: str
    detail: str
    search_text: str
    is_current: bool
    is_default: bool
    is_favorite: bool
    recent_rank: int | None
    is_primary: bool = True
    is_active_provider: bool = False


class _ModelPickerMixin:
    """Searchable model picker and external config mtime sync methods mixed into MossCodeApp."""

    def _picker_home(self) -> Path | None:
        return getattr(self, "_user_home", None) or getattr(self, "_web_config_home", None)

    def _prefs_store(self) -> ModelPrefsStore:
        return ModelPrefsStore(self._picker_home())

    def _load_model_prefs(self) -> ModelPrefs:
        store = self._prefs_store()
        return store.load() if store is not None else ModelPrefs()

    def _record_recent_model(self, provider_name: str, model: str) -> None:
        store = self._prefs_store()
        if store is None:
            return
        pending: deque[tuple[ModelPrefsStore, str, str]] | None = getattr(self, "_recent_model_queue", None)
        if pending is None:
            pending = deque()
            self._recent_model_queue = pending
        pending.append((store, provider_name, model))
        if not getattr(self, "_recent_model_draining", False):
            self._recent_model_draining = True
            self.run_worker(self._drain_recent_models(), group="model-recent")

    async def _drain_recent_models(self) -> None:
        pending: deque[tuple[ModelPrefsStore, str, str]] = getattr(self, "_recent_model_queue", deque())
        try:
            while pending:
                store, provider_name, model = pending.popleft()
                try:
                    await asyncio.to_thread(store.record_recent, provider_name, model)
                except (OSError, FileLockTimeout):
                    pass
        finally:
            self._recent_model_draining = False
            if pending:
                self._recent_model_draining = True
                self.run_worker(self._drain_recent_models(), group="model-recent")

    def _record_disk_snapshot(self, path: Path, reloaded: Settings) -> None:
        self._disk_config_snapshot = (
            reloaded.default_provider,
            {p.name: p.model for p in reloaded.providers},
        )
        with suppress(OSError):
            st = path.stat()
            self._settings_stamp = (str(path), st.st_mtime_ns, st.st_size)

    def reload_settings_from_disk(self, *, force: bool = False) -> bool:
        """Hot-reload the associated config.yaml when modified externally (e.g. via `moss setup --add`)."""
        source = getattr(self.settings, "source", None) if self.settings is not None else None
        if source is None:
            return False
        path = Path(source)
        try:
            st = path.stat()
        except OSError:
            return False
        stamp = (str(path), st.st_mtime_ns, st.st_size)
        if not force and getattr(self, "_settings_stamp", None) == stamp:
            return False
        try:
            reloaded = load_settings(path)
            protect_providers(reloaded.providers)
        except (ConfigError, OSError, UnicodeError):
            return False
        merged = self._merge_reloaded_providers(reloaded, persisted_provider="")
        self.settings = replace(reloaded, providers=merged)
        self._configured_providers = reloaded.providers
        self.conversation.provider_configs = merged
        self._record_disk_snapshot(path, reloaded)
        return True

    def _enqueue_external_config_sync(self, path: Path) -> None:
        self._external_config_pending_path = path
        if getattr(self, "_external_config_syncing", False):
            return
        self._external_config_syncing = True
        self.run_worker(self._drain_external_config_sync(), group="external-config-sync")

    async def _drain_external_config_sync(self) -> None:
        try:
            while getattr(self, "_external_config_pending_path", None) is not None:
                path: Path = self._external_config_pending_path
                self._external_config_pending_path = None
                await self._sync_external_config_change_async(path)
        finally:
            self._external_config_syncing = False

    def _poll_external_config_change(self) -> None:
        source = getattr(self.settings, "source", None) if self.settings is not None else None
        if source is None:
            return
        user_home = self._picker_home()
        if is_project_file(source, home=user_home):
            return
        path = Path(source)
        try:
            st = path.stat()
        except OSError:
            if not path.is_file() and self._configured_providers:
                self._enqueue_external_config_sync(path)
            return
        stamp = (str(path), st.st_mtime_ns, st.st_size)
        if stamp == getattr(self, "_settings_stamp", None):
            return
        self._enqueue_external_config_sync(path)

    async def _sync_external_config_change_async(self, path: Path) -> None:
        """Hot-sync external `config.yaml` changes (e.g. `moss setup --add` or manual edits)."""
        if self._closing or self._generating:
            return
        user_home = self._picker_home()
        if is_project_file(path, home=user_home):
            return
        if not path.is_file():
            if self._configured_providers:
                await self._reset_session_unconfigured(path)
            return
        try:
            st = path.stat()
            stamp = (str(path), st.st_mtime_ns, st.st_size)
        except OSError:
            return
        if stamp == getattr(self, "_settings_stamp", None):
            return
        try:

            def _load() -> Settings:
                loaded = load_settings(path, home=user_home)
                protect_providers(loaded.providers)
                return loaded

            reloaded = await asyncio.to_thread(_load)
        except (ConfigError, OSError, UnicodeError):
            return
        try:
            st_now = path.stat()
            stamp_now = (str(path), st_now.st_mtime_ns, st_now.st_size)
        except OSError:
            return
        if getattr(self, "_settings_stamp", None) == stamp_now:
            return

        prev_default, prev_models = getattr(self, "_disk_config_snapshot", (None, {}))
        after_models = {p.name: p.model for p in reloaded.providers}
        default_changed = reloaded.default_provider != prev_default
        active_model_changed = self.provider_name in after_models and after_models.get(
            self.provider_name
        ) != prev_models.get(self.provider_name)
        target_provider: str | None = None
        persisted_target = ""
        if default_changed and reloaded.default_provider and reloaded.default_provider in after_models:
            target_provider = reloaded.default_provider
            persisted_target = reloaded.default_provider
        elif self.provider_name not in after_models:
            if reloaded.default_provider and reloaded.default_provider in after_models:
                target_provider = reloaded.default_provider
            elif reloaded.providers:
                target_provider = reloaded.providers[0].name
        elif active_model_changed:
            target_provider = self.provider_name
            persisted_target = self.provider_name

        merged = self._merge_reloaded_providers(reloaded, persisted_provider=persisted_target)
        self.settings = replace(reloaded, providers=merged)
        self._configured_providers = reloaded.providers
        self.conversation.provider_configs = merged
        self._record_disk_snapshot(path, reloaded)

        if target_provider is not None and not self._generating:
            target_cfg = next((p for p in merged if p.name == target_provider), None)
            installed = getattr(self, "_installed_provider_config", None) or self.conversation.provider_config
            already_active = (
                target_cfg is not None
                and self.provider_name == target_cfg.name
                and (self.model or target_cfg.model) == target_cfg.model
                and (installed is None or installed == target_cfg)
            )
            if not already_active:
                await self.switch_model(target_provider)
        self._rerender_open_model_picker_in_place()

    def _build_model_choices(self) -> list[ModelChoice]:
        providers: tuple[ProviderConfig, ...] = self._configured_providers or (
            self.settings.providers if self.settings is not None else ()
        )
        if not providers:
            return []
        prefs = self._load_model_prefs()
        fav_order = {key: idx for idx, key in enumerate(prefs.favorites)}
        recent_order = {key: idx for idx, key in enumerate(prefs.recent)}
        default_provider = self.settings.default_provider if self.settings is not None else None
        active_provider = self.provider_name
        active_model = self.model or (
            self.conversation.provider_config.model if self.conversation.provider_config is not None else ""
        )

        primary_choices: list[ModelChoice] = []
        sibling_choices: list[ModelChoice] = []
        seen_keys: set[str] = set()
        user_home = self._picker_home()
        siblings_by_provider: dict[str, list] = {
            item.name: _sibling_models(
                item,
                active_model if item.name == active_provider else item.model,
                home=user_home,
            )
            for item in providers
        }

        multi_provider = len(providers) > 1
        for item in providers:
            disp_name = provider_display_name(item)
            shown_model = item.model
            key = model_key(item.name, shown_model)
            is_current = item.name == active_provider and (not active_model or shown_model == active_model)
            is_default = item.name == default_provider
            is_fav = key in fav_order
            recent_rank = recent_order.get(key)

            detail_parts: list[str] = []
            if multi_provider:
                detail_parts.append(disp_name)
            if is_default:
                detail_parts.append("默认")

            label = shown_model or disp_name
            primary_choices.append(
                ModelChoice(
                    provider_name=item.name,
                    model=shown_model,
                    override=None,
                    display_name=label,
                    detail=" · ".join(detail_parts),
                    search_text=f"{disp_name} {item.name} {shown_model} {item.preset or ''}",
                    is_current=is_current,
                    is_default=is_default,
                    is_favorite=is_fav,
                    recent_rank=recent_rank,
                    is_primary=True,
                    is_active_provider=(item.name == active_provider),
                )
            )
            seen_keys.add(key)

            if item.name == active_provider and active_model and active_model != item.model:
                override_key = model_key(item.name, active_model)
                if override_key not in seen_keys:
                    seen_keys.add(override_key)
                    primary_choices.append(
                        ModelChoice(
                            provider_name=item.name,
                            model=active_model,
                            override=active_model,
                            display_name=active_model,
                            detail=disp_name if multi_provider else "",
                            search_text=f"{disp_name} {item.name} {active_model} {item.preset or ''}",
                            is_current=True,
                            is_default=False,
                            is_favorite=override_key in fav_order,
                            recent_rank=recent_order.get(override_key),
                            is_primary=True,
                            is_active_provider=True,
                        )
                    )

            for mid, _info in siblings_by_provider.get(item.name, ()):
                sib_key = model_key(item.name, mid)
                if sib_key in seen_keys:
                    continue
                seen_keys.add(sib_key)
                sib_current = item.name == active_provider and mid == active_model
                sibling_choices.append(
                    ModelChoice(
                        provider_name=item.name,
                        model=mid,
                        override=mid,
                        display_name=mid,
                        detail=disp_name if multi_provider else "",
                        search_text=f"{disp_name} {item.name} {mid} {item.preset or ''}",
                        is_current=sib_current,
                        is_default=False,
                        is_favorite=sib_key in fav_order,
                        recent_rank=recent_order.get(sib_key),
                        is_primary=False,
                        is_active_provider=(item.name == active_provider),
                    )
                )

        choices = primary_choices + sibling_choices
        provider_order = {item.name: idx for idx, item in enumerate(providers)}

        def _sort_key(c: ModelChoice):
            key = model_key(c.provider_name, c.model)
            if c.is_favorite:
                return (0, fav_order.get(key, 999), 0, c.display_name)
            if c.is_primary:
                return (1, provider_order.get(c.provider_name, 999), 0 if c.override is None else 1, "")
            if c.recent_rank is not None:
                return (2, c.recent_rank, 0, c.display_name)
            return (3, 0 if c.is_active_provider else 1, provider_order.get(c.provider_name, 999), "")

        choices.sort(key=_sort_key)
        return choices

    def _format_choice_row(self, choice: ModelChoice, *, pad_width: int = 0) -> Text:
        prefix = "★ " if choice.is_favorite else ""
        suffix = "  ✓" if choice.is_current else ""
        primary = f"{prefix}{choice.display_name}{suffix}"
        if not choice.detail:
            return Text(primary)
        if pad_width > len(primary):
            primary = primary + " " * (pad_width - len(primary))
        return choice_row(primary, choice.detail, muted_color=self.muted_color)

    def _picker_choice_config(self, choice: ModelChoice | None) -> ProviderConfig | None:
        if choice is None:
            return None
        providers: tuple[ProviderConfig, ...] = self._configured_providers or (
            self.settings.providers if self.settings is not None else ()
        )
        base = next((item for item in providers if item.name == choice.provider_name), None)
        if base is None:
            return None
        if choice.override is None or choice.override == base.model:
            return base
        try:
            return with_model(base, choice.override)
        except ConfigError:
            return base

    def _picker_effort_levels(self, config: ProviderConfig | None) -> tuple[str | None, ...]:
        if not supports_thinking(config):
            return ()
        assert config is not None
        levels: list[str | None] = [None]
        for level in THINKING_LEVELS:
            try:
                thinking_options(config, level)
            except Unsupported:
                continue
            levels.append(level)
        return tuple(levels) if len(levels) > 1 else ()

    def _render_model_effort(self) -> None:
        if not self.query("#model-effort"):
            return
        bar = self.query_one("#model-effort", Static)
        if not getattr(self, "_model_picker_active", False):
            bar.display = False
            return
        choice = self._current_picker_choice()
        cfg = self._picker_choice_config(choice)
        levels = self._picker_effort_levels(cfg)
        if not levels:
            bar.display = False
            self.call_later(self._fit_chat)
            return
        selected = getattr(self, "_picker_effort", None)
        if selected not in levels:
            selected = None
            self._picker_effort = None
        dots_map = {
            None: ("◐", "默认", MUTED_COLOR),
            "off": ("○ ○ ○", "off", MUTED_COLOR),
            "low": ("● ○ ○", "low", PARAMETER_COLOR),
            "medium": ("● ● ○", "medium", PARAMETER_COLOR),
            "high": ("● ● ●", "high", PARAMETER_COLOR),
        }
        dots, label, color = dots_map.get(selected, ("◐", str(selected), PARAMETER_COLOR))
        line = Text()
        line.append("思考强度  ", style=MUTED_COLOR)
        for ch in dots:
            line.append(ch, style=color if ch in ("●", "◐") else MUTED_COLOR)
        line.append(f"  {label}", style=f"bold {color}" if selected not in (None, "off") else MUTED_COLOR)
        line.append("   ← / → 调节", style=MUTED_COLOR)
        bar.update(line)
        bar.display = True
        self.call_later(self._fit_chat)

    def action_model_effort(self, direction: int) -> None:
        """Left / Right inside /model: adjust session thinking effort for the highlighted model."""
        if not getattr(self, "_model_picker_active", False):
            return
        cfg = self._picker_choice_config(self._current_picker_choice())
        levels = self._picker_effort_levels(cfg)
        if not levels:
            return
        current = getattr(self, "_picker_effort", None)
        idx = levels.index(current) if current in levels else 0
        self._picker_effort = levels[(idx + direction) % len(levels)]
        self._render_model_effort()

    def open_model_picker(self) -> None:
        """Open the unified searchable /model picker inside #model-panel."""
        if self._approval_request or self._question or self._generating:
            return
        if self.query("#connect-panel") and self.query_one("#connect-panel").display:
            return
        self.reload_settings_from_disk()
        self._model_picker_choices = self._build_model_choices()
        if not self._model_picker_choices:
            self.open_connect()
            return
        self._model_picker_active = True
        self._picker_effort = getattr(self.conversation, "thinking", None)
        self._pick = None
        self._on_cancel = None
        search = self.query_one("#model-filter", Input)
        search.value = ""
        search.display = True
        self.query_one("#model-help", Static).update(MODEL_PICKER_HELP)
        self._render_model_picker("")
        self._show_panel("切换模型 · 保留当前对话", len(self._model_picker_filtered))
        self._render_model_effort()
        search.focus()
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self.run_worker(
                self._refresh_picker_live_models_async(force=False),
                group="model-live-refresh",
                exclusive=True,
            )

    def _render_model_picker(self, query: str, *, preserve_target: tuple[str, str] | None = None) -> None:
        all_choices: list[ModelChoice] = getattr(self, "_model_picker_choices", [])
        if query.strip():
            scored = []
            for idx, choice in enumerate(all_choices):
                score = fuzzy_score(query, choice.search_text)
                if score is not None:
                    scored.append((score, -idx, choice))
            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            filtered = [item[2] for item in scored]
        else:
            filtered = list(all_choices)
        self._model_picker_filtered = filtered
        picker = self.query_one("#models", OptionList)
        picker.clear_options()
        if filtered:
            pad_width = min(
                36,
                max(
                    len(("★ " if c.is_favorite else "") + c.display_name + ("  ✓" if c.is_current else ""))
                    for c in filtered
                ),
            )
            picker.add_options([self._format_choice_row(c, pad_width=pad_width) for c in filtered])
            target_idx = None
            if preserve_target is not None:
                target_idx = next(
                    (i for i, c in enumerate(filtered) if (c.provider_name, c.model) == preserve_target),
                    None,
                )
            if target_idx is None:
                target_idx = next((i for i, c in enumerate(filtered) if c.is_current), 0)
            picker.highlighted = target_idx
        else:
            picker.add_options([Text("未找到匹配的模型（可按 Ctrl+N 添加新服务）", style=MUTED_COLOR)])
            picker.highlighted = 0
        self._panel_rows = max(1, len(filtered))
        picker.styles.height = min(8, self._panel_rows)
        self._render_model_effort()
        self.call_later(self._fit_chat)

    def _current_picker_choice(self) -> ModelChoice | None:
        if not getattr(self, "_model_picker_active", False):
            return None
        filtered: list[ModelChoice] = getattr(self, "_model_picker_filtered", [])
        if not filtered:
            return None
        idx = self.query_one("#models", OptionList).highlighted
        if idx is None or not (0 <= idx < len(filtered)):
            return None
        return filtered[idx]

    def _merge_reloaded_providers(
        self,
        reloaded: Settings,
        *,
        persisted_provider: str,
    ) -> tuple[ProviderConfig, ...]:
        """Use `reloaded.providers` as the base so newly appended providers are selectable,
        preserving intentional session model overrides for providers that still exist.
        """
        old_configured = {item.name: item for item in self._configured_providers}
        old_active = {item.name: item for item in (self.settings.providers if self.settings is not None else ())}
        merged: list[ProviderConfig] = []
        for item in reloaded.providers:
            prev_active = old_active.get(item.name)
            prev_configured = old_configured.get(item.name)
            if (
                item.name != persisted_provider
                and prev_active is not None
                and prev_configured is not None
                and item.model == prev_configured.model
                and prev_active.model != prev_configured.model
            ):
                try:
                    merged.append(with_model(item, prev_active.model))
                    continue
                except ConfigError:
                    pass
            merged.append(item)
        return tuple(merged)

    async def persist_active_model_silently(self, provider_name: str, override: str | None = None) -> None:
        """Persist non-ephemeral terminal `/model` switches to user `config.yaml`."""
        source = getattr(self.settings, "source", None) if self.settings is not None else None
        user_home = self._picker_home()
        if source is None or is_project_file(source, home=user_home):
            return
        configured = next((item for item in self._configured_providers if item.name == provider_name), None)
        if configured is not None and configured.follow and override is not None:
            return
        path = Path(source)
        ok, _ = await asyncio.to_thread(set_default_model, path, provider_name, override, home=user_home)
        if not ok:
            return
        try:

            def _reload() -> Settings:
                loaded = load_settings(path, home=user_home)
                protect_providers(loaded.providers)
                return loaded

            reloaded = await asyncio.to_thread(_reload)
            merged_providers = self._merge_reloaded_providers(reloaded, persisted_provider=provider_name)
            self.settings = replace(reloaded, providers=merged_providers)
            self._configured_providers = reloaded.providers
            self.conversation.provider_configs = merged_providers
            self._record_disk_snapshot(path, reloaded)
        except Exception:
            pass

    async def _apply_model_choice(
        self,
        choice: ModelChoice,
        *,
        persist_default: bool = False,
        silent_persist: bool = False,
    ) -> None:
        picked_effort = getattr(self, "_picker_effort", getattr(self.conversation, "thinking", None))
        effort_changed = picked_effort != getattr(self.conversation, "thinking", None)
        self._close_model_panel()
        async with self._model_switch_lock:
            if choice.override is None:
                switched = await self._switch_model_unlocked(choice.provider_name)
            else:
                switched = await self._switch_model_unlocked(choice.provider_name, choice.override)
            if effort_changed:
                try:
                    self.conversation.set_thinking(picked_effort)
                except ProviderError:
                    pass
                else:
                    self._status("")
                    label = picked_effort or "默认"
                    await self._local_note(f"└ 思考强度已设为 {label}。")
            if not switched or not persist_default:
                return
            source = getattr(self.settings, "source", None) if self.settings is not None else None
            user_home = self._picker_home()
            if source is None:
                if not silent_persist:
                    await self._local_note("└ 当前配置无关联文件，仅在本次会话生效。")
                return
            if is_project_file(source, home=user_home):
                if not silent_persist:
                    await self._local_note(f"└ 当前使用的是项目配置 {source}，为避免改动仓库文件，未写入默认模型。")
                return
            configured = next(
                (item for item in self._configured_providers if item.name == choice.provider_name),
                None,
            )
            if configured is not None and configured.follow and choice.override is not None:
                if not silent_persist:
                    await self._local_note(
                        f"└ {choice.provider_name} 跟随 {FOLLOWED[configured.follow]}，模型覆盖 {choice.override} 仅在本次会话生效，未写入默认配置；如需将该提供商设为默认，请对其主条目按 Ctrl+D。"
                    )
                return
            path = Path(source)
            ok, message = await asyncio.to_thread(
                set_default_model, path, choice.provider_name, choice.override, home=user_home
            )
            if ok:
                try:

                    def _reload_and_protect() -> Settings:
                        loaded = load_settings(path, home=user_home)
                        protect_providers(loaded.providers)
                        return loaded

                    reloaded = await asyncio.to_thread(_reload_and_protect)
                    merged_providers = self._merge_reloaded_providers(
                        reloaded,
                        persisted_provider=choice.provider_name,
                    )
                    self.settings = replace(reloaded, providers=merged_providers)
                    self._configured_providers = reloaded.providers
                    self.conversation.provider_configs = merged_providers
                    self._record_disk_snapshot(path, reloaded)
                    installed = getattr(self, "_installed_provider_config", None) or self.conversation.provider_config
                    reloaded_active = next((item for item in merged_providers if item.name == self.provider_name), None)
                    if (
                        reloaded_active is not None
                        and choice.provider_name == self.provider_name
                        and installed is not None
                        and reloaded_active != installed
                    ):
                        await self._switch_model(reloaded_active, force=True)
                except Exception:
                    pass
            if not silent_persist or not ok:
                await self._local_note(("└ " if ok else "! ") + message)

    def action_open_models(self) -> None:
        """Alt+M shortcut to open the unified searchable model picker."""
        if self._approval_request or self._question or self._generating:
            return
        if self.query("#connect-panel") and self.query_one("#connect-panel").display:
            return
        if self.query_one("#model-panel").display:
            if getattr(self, "_model_picker_active", False):
                self._close_model_panel()
            return
        self.open_model_picker()

    def action_model_set_default(self) -> None:
        """Ctrl+D inside the model picker: switch and persist as global default."""
        choice = self._current_picker_choice()
        if choice is None:
            return
        self.run_worker(self._apply_model_choice(choice, persist_default=True), group="model-switch")

    def action_model_toggle_favorite(self) -> None:
        """Ctrl+F inside the model picker: toggle ★ favorite pinning."""
        choice = self._current_picker_choice()
        if choice is None:
            return
        store = self._prefs_store()
        if store is None:
            self._hint("当前会话未关联用户配置文件，无法保存收藏")
            return
        self.run_worker(self._toggle_favorite_async(store, choice), group="model-prefs", exclusive=True)

    async def _toggle_favorite_async(self, store: ModelPrefsStore, choice: ModelChoice) -> None:
        try:
            added = await asyncio.to_thread(store.toggle_favorite, choice.provider_name, choice.model)
        except (OSError, FileLockTimeout) as exc:
            self._hint(f"保存收藏失败：{exc}")
            return
        if not getattr(self, "_model_picker_active", False):
            return
        self._model_picker_choices = self._build_model_choices()
        query = self.query_one("#model-filter", Input).value
        self._render_model_picker(query)
        disp = provider_display_name(choice.provider_name)
        self._hint(f"已收藏 ★ {disp}/{choice.model}" if added else f"已取消收藏 {disp}/{choice.model}")

    def action_model_open_connect(self) -> None:
        """Ctrl+N inside the model picker: jump straight to /connect wizard."""
        if not getattr(self, "_model_picker_active", False):
            return
        self._close_model_panel()
        self.open_connect()

    def action_model_refresh_live(self) -> None:
        """Ctrl+R inside the model picker: force-refresh live `/models` lists from configured endpoints."""
        if not getattr(self, "_model_picker_active", False):
            return
        self._hint("正在从服务端拉取实时模型列表…")
        self.run_worker(
            self._refresh_picker_live_models_async(force=True),
            group="model-live-refresh",
            exclusive=True,
        )

    def _rerender_open_model_picker_in_place(self) -> None:
        if not getattr(self, "_model_picker_active", False):
            return
        current = self._current_picker_choice()
        preserve = (current.provider_name, current.model) if current is not None else None
        self._model_picker_choices = self._build_model_choices()
        query = self.query_one("#model-filter", Input).value if self.query("#model-filter") else ""
        self._render_model_picker(query, preserve_target=preserve)

    async def _refresh_picker_live_models_async(self, *, force: bool = False) -> None:
        providers: tuple[ProviderConfig, ...] = self._configured_providers or (
            self.settings.providers if self.settings is not None else ()
        )
        if not providers:
            return
        user_home = self._picker_home()
        cache_store = LiveModelCacheStore(user_home)
        targets = [
            item
            for item in providers
            if not item.follow and (force or not cache_store.is_fresh(item.name, item.protocol, item.base_url))
        ]
        if not targets:
            if force:
                self._hint("当前提供方的模型列表由跟随设置管理")
            return
        transport = getattr(self, "_live_probe_transport", None)
        vault = getattr(self, "_connect_vault", None)
        results = await asyncio.gather(
            *(
                probe_configured_provider_models(
                    item,
                    home=user_home,
                    vault=vault,
                    transport=transport,
                    timeout=5.0,
                )
                for item in targets
            ),
            return_exceptions=True,
        )
        if self._closing:
            return
        refreshed_count = sum(1 for r in results if not isinstance(r, BaseException) and r.ok and r.models)
        if refreshed_count:
            self._rerender_open_model_picker_in_place()
            if force:
                self._hint(f"已刷新 {refreshed_count} 个提供方的实时模型列表")
        elif force:
            first_err = next(
                (r.error for r in results if not isinstance(r, BaseException) and r.error),
                "服务商未返回实时模型列表",
            )
            self._hint(f"未能拉取实时模型列表：{first_err}")

    async def _reset_session_unconfigured(self, config_path: Path) -> None:
        """Clear terminal session providers cleanly when all providers are removed from config."""
        self._configured_providers = ()
        self.settings = Settings((), None, source=config_path)
        self.conversation.provider_configs = ()
        self._installed_provider_config = None
        self.provider_name = "未配置"
        self.model = ""
        self._settings_stamp = None
        with suppress(Exception):
            await self.conversation.set_provider(_UnconfiguredProvider(), None, None)
        self.conversation.provider_info = None
        self._refresh_context()
        await self._refresh_banner_display()
        self._status("")
        await self._local_note("└ 已移除全部模型提供方（请输入 /connect 重新配置）。")
