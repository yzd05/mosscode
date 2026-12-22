"""Harbor 0.26 installed adapter. The task environment owns execution and verification."""

import asyncio
import hashlib
import json
import shlex
from pathlib import Path

from evals.harbor.results import parse_stream, read_json
from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import ApiError, BaseInstalledAgent, NetworkConnectionError, NonZeroAgentExitCodeError
from harbor.models.model_api_format import ModelApiFormat

ROOT = "/installed-agent/mosscode"
CA_PATH = "/etc/ssl/certs/ca-certificates.crt"
UV_VERSION = "0.11.18"
PYTHON_VERSION = "3.12.13"
FEATURES = {"auto_compact", "context_collapse", "command_auto_background", "max_iterations", "run_budget", "todo_tool"}


def _host_file(value: str | Path | None) -> Path | None:
    if value is None:
        return None
    path = Path(value).resolve()
    if not path.is_file():
        raise ValueError(f"安装文件不存在：{path}")
    return path


def _protocol(api_format) -> str:
    value = getattr(api_format, "value", api_format) or "openai_chat_completions"
    protocol = value.replace("_", "-")
    if protocol not in {"openai-chat-completions", "openai-responses"}:
        raise ValueError(f"不支持的模型协议：{value}")
    return protocol


class MossCodeAgent(BaseInstalledAgent):
    capabilities = AgentCapabilities(base_url=True)
    MODEL_CONNECTION = ModelConnectionSpec(
        default_provider="deepseek",
        agent_provider_access=ProviderAccess(api_key_candidate_names=["DEEPSEEK_API_KEY", "OPENAI_API_KEY"]),
        api_key_destination_names={
            "default": "DEEPSEEK_API_KEY",
            "openai": "OPENAI_API_KEY",
            "openai_responses": "OPENAI_API_KEY",
        },
        base_url_destination_names={"default": "MOSSCODE_EVAL_BASE_URL"},
        supported_api_formats=[ModelApiFormat.OPENAI_CHAT_COMPLETIONS, ModelApiFormat.OPENAI_RESPONSES],
        default_api_format_by_provider={"default": ModelApiFormat.OPENAI_CHAT_COMPLETIONS},
    )

    def __init__(
        self,
        logs_dir,
        *,
        wheel,
        label="candidate",
        features=None,
        prices=None,
        max_output_tokens=16384,
        context_window=128000,
        finish_commands=(),
        uv_binary: str | Path | None = None,
        ca_bundle: str | Path | None = None,
        **kwargs,
    ):
        self.wheel = Path(wheel).resolve()
        self.build = read_json(self.wheel.with_suffix(".json"))
        if hashlib.sha256(self.wheel.read_bytes()).hexdigest() != self.build["wheel_sha256"]:
            raise ValueError("MossCode wheel 与构建记录不一致")
        self.features = features or {}
        if set(self.features) - FEATURES:
            raise ValueError("不支持的评估功能开关")
        self.prices, self.label = prices, label
        self.max_output_tokens, self.context_window = max_output_tokens, context_window
        self.finish_commands = (finish_commands,) if isinstance(finish_commands, str) else tuple(finish_commands)
        self.uv_binary = _host_file(uv_binary)
        self.ca_bundle = _host_file(ca_bundle)
        if isinstance(kwargs.get("model_api_format"), str):
            kwargs["model_api_format"] = kwargs["model_api_format"].replace("-", "_")
        super().__init__(logs_dir, **kwargs)

    @staticmethod
    def name():
        return "mosscode"

    def version(self):
        return self.build["revision"]

    def _api_key_env_name(self):
        connection = self.model_connection
        if connection.api_key_destination_name:
            return connection.api_key_destination_name
        if connection.provider == "openai" or _protocol(connection.model_api_format) == "openai-responses":
            return "OPENAI_API_KEY"
        return "DEEPSEEK_API_KEY"

    def _ca_env(self):
        return {"SSL_CERT_FILE": CA_PATH, "REQUESTS_CA_BUNDLE": CA_PATH} if self.ca_bundle else {}

    async def _ensure_dependencies(self, environment):
        for attempt in range(2):
            try:
                await self.ensure_system_dependencies(environment, ("curl", "ca_certificates"))
                break
            except (NetworkConnectionError, NonZeroAgentExitCodeError):
                if attempt == 1:
                    raise
                await asyncio.sleep(2 * (attempt + 1))

    async def install(self, environment):
        if self.uv_binary is None:
            await self._ensure_dependencies(environment)
        await self.exec_as_root(environment, f"mkdir -p {ROOT}")
        await environment.upload_file(self.wheel, f"{ROOT}/{self.wheel.name}")
        if self.ca_bundle:
            await self.exec_as_root(environment, "mkdir -p /etc/ssl/certs")
            await environment.upload_file(self.ca_bundle, CA_PATH)
            await self.exec_as_root(environment, f"chmod a+r {CA_PATH}")
        if self.uv_binary:
            await self.exec_as_root(environment, f"mkdir -p {ROOT}/bin")
            await environment.upload_file(self.uv_binary, f"{ROOT}/bin/uv")
            await self.exec_as_root(environment, f"chmod +x {ROOT}/bin/uv")
        else:
            await self.exec_as_root(
                environment,
                f"curl --retry 2 -fsSL -o /tmp/uv-install.sh https://astral.sh/uv/{UV_VERSION}/install.sh && "
                f"env UV_INSTALL_DIR={ROOT}/bin UV_NO_MODIFY_PATH=1 sh /tmp/uv-install.sh && "
                "rm -f /tmp/uv-install.sh",
            )
        await self.exec_as_root(
            environment,
            f"{ROOT}/bin/uv venv --python {PYTHON_VERSION} {ROOT}/venv && "
            f"{ROOT}/bin/uv pip install --python {ROOT}/venv/bin/python {shlex.quote(ROOT + '/' + self.wheel.name)} && "
            f"chmod -R a+rX {ROOT}",
            env={"UV_PYTHON_INSTALL_DIR": f"{ROOT}/python", "UV_CACHE_DIR": f"{ROOT}/cache", **self._ca_env()},
        )

    async def configure(self, environment):
        if self.mcp_servers or self.skills_dir:
            raise ValueError("本评估配置不注入 MCP 或自定义 Skill")
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        config = {
            "default_provider": "eval",
            "memory": False,
            "auto_memory": False,
            "persist_sessions": False,
            "coordinator_mode": False,
            **self.features,
            "providers": [
                {
                    "name": "eval",
                    "protocol": _protocol(self.model_connection.model_api_format),
                    "model": self._parsed_model_name,
                    "base_url": self.model_connection.resolved_base_url,
                    "api_key_env": self._api_key_env_name(),
                    "stream_usage": True,
                    "max_output_tokens": self.max_output_tokens,
                    "context_window": self.context_window,
                }
            ],
        }
        local = self.logs_dir / "moss-config.json"
        local.write_text(json.dumps(config), encoding="utf-8")
        await environment.upload_file(local, f"{ROOT}/config.json")
        await self.exec_as_agent(environment, "mkdir -p /tmp/mosscode-eval-home/.mosscode")
        if self.finish_commands:
            hooks = {
                "hooks": [
                    {
                        "id": f"visible-check-{i}",
                        "event": "pre_finish",
                        "action": {"type": "command", "command": command},
                    }
                    for i, command in enumerate(self.finish_commands)
                ]
            }
            local = self.logs_dir / "visible-hooks.json"
            local.write_text(json.dumps(hooks), encoding="utf-8")
            await environment.upload_file(local, "/tmp/mosscode-eval-home/.mosscode/hooks.yaml")
        await self.exec_as_root(environment, f"chmod -R a+rX {ROOT} /tmp/mosscode-eval-home")
        await self.exec_as_agent(
            environment,
            f"{ROOT}/bin/uv pip freeze --python {ROOT}/venv/bin/python > "
            f"{shlex.quote(str(self.environment_logs_dir) + '/dependencies.txt')}",
        )

    async def run(self, instruction, environment, context):
        local = self.logs_dir / "instruction.txt"
        prompt = "/" + instruction.lstrip() if instruction.lstrip().startswith("/") else instruction
        local.write_text(prompt, encoding="utf-8")
        await environment.upload_file(local, f"{ROOT}/instruction.txt")
        await self.exec_as_root(environment, f"chmod a+r {ROOT}/instruction.txt")
        logs = str(self.environment_logs_dir)
        command = (
            f"{ROOT}/venv/bin/moss --config {ROOT}/config.json --trust-project-config "
            f"--permission-mode bypassPermissions --output-format stream-json "
            f"{'--no-hooks ' if not self.finish_commands else ''}-p < {ROOT}/instruction.txt "
            f"> {shlex.quote(logs + '/moss.jsonl')} 2> {shlex.quote(logs + '/stderr.log')}; "
            f"echo $? > {shlex.quote(logs + '/exit-code')}"
        )
        try:
            await self.exec_as_agent(
                environment,
                command,
                env={
                    "HOME": "/tmp/mosscode-eval-home",
                    "XDG_CONFIG_HOME": "/tmp/mosscode-eval-home/.config",
                    self._api_key_env_name(): self.model_connection.api_key or "",
                    **self._ca_env(),
                },
            )
        finally:
            for name in ("moss.jsonl", "stderr.log", "exit-code"):
                try:
                    await asyncio.shield(environment.download_file(f"{logs}/{name}", self.logs_dir / name))
                except BaseException:
                    pass
            self.populate_context_post_run(context)
        stop = context.metadata["mosscode"]["stop"]
        if stop == "error":
            raise ApiError("MossCode 模型请求失败；详情保留在私有 Agent 日志")
        if stop == "missing_result":
            raise NonZeroAgentExitCodeError("MossCode 没有完整结果；详情保留在私有 Agent 日志")

    def populate_context_post_run(self, context):
        path = self.logs_dir / "moss.jsonl"
        info = parse_stream(path.read_text(encoding="utf-8"), self.prices) if path.exists() else parse_stream("")
        info.update({"revision": self.build["revision"], "wheel_sha256": self.build["wheel_sha256"]})
        context.n_input_tokens = info["input_tokens"]
        context.n_output_tokens = info["output_tokens"]
        context.n_cache_tokens = info["cached_input_tokens"]
        context.cost_usd = info["cost_usd"]
        context.metadata = {**(context.metadata or {}), "mosscode": info}
