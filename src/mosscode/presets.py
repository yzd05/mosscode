"""Vendor presets: a `preset` entry fills in default protocol, address, model and key variable.

Each field the entry writes itself wins, so a preset is only a shorter way to write the same entry. Default models
are names the model catalog knows (tests/test_presets.py checks), so the window and prices come with them.
"""

from dataclasses import dataclass

PRESET_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("provider", "供应商", "模型厂商的 API"),
    ("relay", "中转", "一个密钥，多家模型或兼容中转站"),
    ("local", "本机", "本地运行，免密钥"),
)

PRESET_DISPLAY_ORDER: tuple[str, ...] = (
    "anthropic",
    "openai",
    "gemini",
    "deepseek",
    "kimi",
    "glm",
    "qwen",
    "openrouter",
    "ollama",
    "lmstudio",
    "llamacpp",
)

RETIRED_PRESETS: frozenset[str] = frozenset({"claude-cli", "codex-cli", "gemini-cli", "copilot"})


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    protocol: str
    base_url: str | None
    model: str
    api_key_env: str
    catalog_model: str | None = None
    auth_type: str | None = None
    category: str = "provider"


PRESETS = {
    item.key: item
    for item in (
        Preset(
            "deepseek",
            "DeepSeek",
            "openai-chat-completions",
            "https://api.deepseek.com",
            "deepseek-flash",
            "DEEPSEEK_API_KEY",
            category="provider",
        ),
        Preset(
            "kimi",
            "Kimi（月之暗面）",
            "openai-chat-completions",
            "https://api.moonshot.cn/v1",
            "kimi-k3.1-pro",
            "MOONSHOT_API_KEY",
            category="provider",
        ),
        Preset(
            "glm",
            "智谱 GLM",
            "openai-chat-completions",
            "https://open.bigmodel.cn/api/paas/v4",
            "glm-5.3",
            "ZHIPUAI_API_KEY",
            category="provider",
        ),
        Preset(
            "qwen",
            "通义千问（阿里云百炼）",
            "openai-chat-completions",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus",
            "DASHSCOPE_API_KEY",
            category="provider",
        ),
        Preset(
            "gemini",
            "Google Gemini",
            "openai-chat-completions",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-2.5-flash",
            "GEMINI_API_KEY",
            category="provider",
        ),
        Preset(
            "openrouter",
            "OpenRouter",
            "openai-chat-completions",
            "https://openrouter.ai/api/v1",
            "anthropic/claude-sonnet-5.5",
            "OPENROUTER_API_KEY",
            "claude-sonnet-5-5",
            category="relay",
        ),
        Preset(
            "anthropic",
            "Anthropic（Claude）",
            "anthropic-messages",
            None,
            "claude-sonnet-5-5",
            "ANTHROPIC_API_KEY",
            category="provider",
        ),
        Preset("openai", "OpenAI", "openai-responses", None, "gpt-5.6", "OPENAI_API_KEY", category="provider"),
        Preset(
            "ollama",
            "Ollama（本地免密钥）",
            "openai-chat-completions",
            "http://127.0.0.1:11434/v1",
            "llama3.1",
            "",
            auth_type="none",
            category="local",
        ),
        Preset(
            "lmstudio",
            "LM Studio（本地免密钥）",
            "openai-chat-completions",
            "http://127.0.0.1:1234/v1",
            "llama3.1",
            "",
            "ollama/llama3.1",
            auth_type="none",
            category="local",
        ),
        Preset(
            "llamacpp",
            "llama.cpp（本地免密钥）",
            "openai-chat-completions",
            "http://127.0.0.1:8080/v1",
            "llama3.1",
            "",
            "ollama/llama3.1",
            auth_type="none",
            category="local",
        ),
    )
}
CREDENTIALS = ("api_key", "api_key_env", "api_key_keyring")


def expand(raw: dict) -> dict:
    """The entry with what its preset stands for filled in where the entry is silent."""
    from .config import ConfigError

    key = raw.get("preset")
    if isinstance(key, str) and key in RETIRED_PRESETS:
        raise ConfigError(
            f"preset: {key}（订阅 / 设备码登录）已移除；请改用标准 API 预设（如 anthropic、openai、gemini、openrouter）"
            "并配置 API 密钥，或使用 follow: claude-code / codex。"
        )
    preset = PRESETS.get(key) if isinstance(key, str) else None
    if preset is None:
        raise ConfigError("preset 需为 " + "、".join(PRESETS) + " 之一。")
    data = dict(raw)
    data.setdefault("protocol", preset.protocol)
    data.setdefault("model", preset.model)
    if preset.catalog_model and data["model"] == preset.model:
        data.setdefault("catalog_model", preset.catalog_model)
    if preset.base_url is not None:
        data.setdefault("base_url", preset.base_url)
    if preset.auth_type is not None:
        data.setdefault("auth_type", preset.auth_type)
    if preset.api_key_env and data.get("auth_type") != "none" and not any(data.get(field) for field in CREDENTIALS):
        data["api_key_env"] = preset.api_key_env
    return data
