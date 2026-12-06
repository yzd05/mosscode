"""The hook events, their condition fields, allowed actions and how they run."""

from dataclasses import dataclass

ACTIONS = ("command", "prompt", "http", "agent")
EXTERNAL = ("command", "http", "agent")
COMMON_FIELDS = ("event", "agent", "agent_type")
TOOL_FIELDS = ("tool", "path", "command", "worktree")


@dataclass(frozen=True)
class EventSpec:
    fields: tuple[str, ...]
    actions: tuple[str, ...]
    background: bool = False
    sync_only: bool = False
    feedback: bool = False
    tool: bool = False


EVENTS: dict[str, EventSpec] = {
    "session_start": EventSpec(("source",), ACTIONS, feedback=True),
    "session_end": EventSpec(("reason",), EXTERNAL),
    "turn_start": EventSpec(("prompt",), ACTIONS, feedback=True),
    "turn_end": EventSpec(("reason",), EXTERNAL),
    "pre_finish": EventSpec(("iteration", "attempt"), ("command",), sync_only=True),
    "pre_send": EventSpec(("iteration",), ACTIONS, background=True),
    "post_receive": EventSpec(("iteration", "tool_calls"), EXTERNAL, background=True),
    "pre_tool_use": EventSpec(TOOL_FIELDS, ACTIONS, sync_only=True, feedback=True, tool=True),
    "post_tool_use": EventSpec((*TOOL_FIELDS, "error", "code"), ACTIONS, feedback=True, tool=True),
    "permission_request": EventSpec((*TOOL_FIELDS, "risk"), EXTERNAL, background=True, tool=True),
    "compact": EventSpec(("trigger",), EXTERNAL),
    "error": EventSpec(("error",), EXTERNAL),
    "subagent_start": EventSpec(
        ("task_id", "description", "background", "worktree"), ("command", "http", "prompt"), feedback=True
    ),
    "subagent_stop": EventSpec(
        ("task_id", "status", "background", "worktree", "worktree_kept"), EXTERNAL, background=True
    ),
}

TOOL_EVENTS = frozenset(name for name, spec in EVENTS.items() if spec.tool)
ALL_FIELDS = frozenset((*COMMON_FIELDS, *(field for spec in EVENTS.values() for field in spec.fields)))


def fields_of(event: str) -> tuple[str, ...]:
    return (*COMMON_FIELDS, *EVENTS[event].fields)
