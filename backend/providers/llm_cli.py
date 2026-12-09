"""Subscription bridge: the provider's own signed-in command-line app drafts the plan.

The user installs the official CLI and signs in there; OpenAuteur never sees the password
or token. We find the CLI with ``shutil.which``, run it non-interactively with an argument
list (never a shell) and a timeout, and hand the JSON back to ``normalize_plan``.

Terms (checked 2026-12-08, see ``docs/PROGRESS.md``): a subscription path is offered only where
the provider's terms don't rule out another app driving its CLI with a consumer plan.

* OpenAI Codex CLI: offered. ``codex exec`` is the CLI's documented non-interactive mode and
  ChatGPT plans include Codex CLI use; nothing in OpenAI's terms bars a local app from
  starting the user's own CLI. OpenAI recommends API keys for CI-style automation, so the UI
  says this uses the user's own plan limits and that an API key is the steadier option.
* Claude Code: not offered. Anthropic's Claude Code legal page says products built on
  Claude must use API keys and must not route requests through Free/Pro/Max credentials.
* Gemini CLI: not offered. Google's Gemini CLI terms call third-party software reaching the
  services behind Gemini CLI with its Google-account sign-in a violation, and accounts have
  been suspended for it.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from .llm import LLMProvider, LLMRequest, ModelOption, ProviderError, TestResult, register, strict_schema

STATUS_TIMEOUT_SEC = 15.0


@dataclass(frozen=True)
class CliInfo:
    binary: str
    app_name: str
    install_url: str
    install_command: str
    sign_in_command: str
    subscription_allowed: bool
    terms_note: str
    terms_url: str
    api_key_provider: str


def _run(args: list[str], *, stdin: Optional[str] = None, cwd: Optional[Path] = None, timeout: float) -> subprocess.CompletedProcess[str]:
    """Run a CLI with an argument list (no shell). Indirection so tests can mock it."""
    return subprocess.run(  # noqa: S603 - fixed argument list, no shell
        args,
        input=stdin,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


runner: Callable[..., subprocess.CompletedProcess[str]] = _run
which: Callable[[str], Optional[str]] = shutil.which


class CliProvider(LLMProvider):
    kind = "cli"
    info: CliInfo

    def path(self) -> Optional[str]:
        return which(self.info.binary)

    async def signed_in(self, exe: str) -> tuple[bool, str]:
        return False, "Sign-in check not available."

    async def status(self, settings: Any) -> dict[str, Any]:
        exe = self.path()
        if not exe:
            return {"state": "not_installed", "detail": f"Install {self.info.app_name}: {self.info.install_command}"}
        if not self.info.subscription_allowed:
            return {"state": "not_offered", "detail": self.info.terms_note, "path": exe}
        ok, detail = await self.signed_in(exe)
        if not ok:
            return {
                "state": "not_signed_in",
                "detail": f"Run `{self.info.sign_in_command}` in a terminal once and sign in there. {detail}".strip(),
                "path": exe,
            }
        return {"state": "ready", "detail": detail, "path": exe}

    def describe(self) -> dict[str, Any]:
        info = self.info
        return {
            **super().describe(),
            "cli": {
                "binary": info.binary,
                "app_name": info.app_name,
                "install_url": info.install_url,
                "install_command": info.install_command,
                "sign_in_command": info.sign_in_command,
                "subscription_allowed": info.subscription_allowed,
                "terms_note": info.terms_note,
                "terms_url": info.terms_url,
                "api_key_provider": info.api_key_provider,
            },
        }

    async def test(self, settings: Any) -> TestResult:
        st = await self.status(settings)
        return TestResult(st["state"] == "ready", st.get("detail") or st["state"])

    def require_ready_exe(self) -> str:
        if not self.info.subscription_allowed:
            raise ProviderError(f"{self.info.app_name}: {self.info.terms_note}")
        exe = self.path()
        if not exe:
            raise ProviderError(f"{self.info.app_name} isn't installed ({self.info.install_command}).")
        return exe


def _prompt_with_schema(req: LLMRequest) -> str:
    """Flatten the chat into one prompt for a CLI that takes a single message."""
    lines = [req.system, ""] if req.system else []
    for message in req.messages[:-1]:
        lines.append(f"{message['role'].upper()}: {message['content']}")
    lines.append(req.messages[-1]["content"] if req.messages else "")
    if req.schema is not None:
        lines += ["", "Reply with ONLY one JSON object (no Markdown, no prose) matching this JSON schema:", json.dumps(req.schema)]
    return "\n".join(lines)


class CodexCliProvider(CliProvider):
    id = "codex_cli"
    label = "ChatGPT plan via Codex CLI"
    default_model = ""
    description = "Uses your own ChatGPT plan limits through OpenAI's Codex CLI. You sign in inside Codex; OpenAuteur never sees your account."
    models = [ModelOption("", "Codex default"), ModelOption("gpt-6.2-sol", "GPT-6.2 Sol"), ModelOption("gpt-6-luna", "GPT-6 Luna")]
    info = CliInfo(
        binary="codex",
        app_name="OpenAI Codex CLI",
        install_url="https://developers.openai.com/codex/cli",
        install_command="npm install -g @openai/codex",
        sign_in_command="codex login",
        subscription_allowed=True,
        terms_note=(
            "Uses your own ChatGPT plan's Codex limits. OpenAI recommends an API key for automated use, "
            "so the OpenAI API-key option is the steadier choice for heavy use."
        ),
        terms_url="https://developers.openai.com/codex/auth",
        api_key_provider="openai",
    )

    async def signed_in(self, exe: str) -> tuple[bool, str]:
        try:
            result = await asyncio.to_thread(runner, [exe, "login", "status"], timeout=STATUS_TIMEOUT_SEC)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"({type(exc).__name__})"
        text = f"{result.stdout}\n{result.stderr}".strip()
        if result.returncode == 0 and "logged in" in text.lower() and "not logged in" not in text.lower():
            first = text.splitlines()[0] if text else "Signed in."
            return True, first[:120]
        return False, ""

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        exe = self.require_ready_exe()
        with tempfile.TemporaryDirectory(prefix="openauteur_codex_") as tmp:
            work = Path(tmp)
            # Relative file names + cwd keep temp paths out of the argument list; the prompt goes on stdin.
            args = [
                exe, "exec",
                "--skip-git-repo-check",
                "--sandbox", "read-only",
                "--color", "never",
                "--output-last-message", "plan.json",
            ]
            if req.schema is not None:
                (work / "schema.json").write_text(json.dumps(strict_schema(req.schema)), encoding="utf-8")
                args += ["--output-schema", "schema.json"]
            model = self.resolve_model(req, settings)
            if model:
                args += ["--model", model]
            args.append("-")
            try:
                result = await asyncio.to_thread(runner, args, stdin=_prompt_with_schema(req), cwd=work, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raise ProviderError(f"Codex CLI took longer than {timeout:g} s.") from exc
            except OSError as exc:
                raise ProviderError(f"Codex CLI couldn't start: {exc}") from exc
            out = work / "plan.json"
            text = out.read_text(encoding="utf-8") if out.is_file() else ""
            if result.returncode != 0 or not text.strip():
                tail = (result.stderr or result.stdout or "").strip().splitlines()[-3:]
                raise ProviderError(f"Codex CLI exited with {result.returncode}: {' '.join(tail)[:300]}")
            return text


class BlockedCliProvider(CliProvider):
    """Detected and explained, but never run: the provider's terms don't allow this path."""

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        self.require_ready_exe()
        raise ProviderError("unreachable")


class ClaudeCliProvider(BlockedCliProvider):
    id = "claude_cli"
    label = "Claude plan via Claude Code"
    description = "Not offered: Anthropic doesn't allow other apps to use a Claude Free/Pro/Max subscription."
    info = CliInfo(
        binary="claude",
        app_name="Claude Code",
        install_url="https://code.claude.com/docs/en/setup",
        install_command="npm install -g @anthropic-ai/claude-code",
        sign_in_command="claude",
        subscription_allowed=False,
        terms_note=(
            "Anthropic's terms say apps built on Claude must use API keys and may not route requests "
            "through a Claude Free, Pro or Max plan, so OpenAuteur doesn't drive Claude Code. Use an "
            "Anthropic API key instead."
        ),
        terms_url="https://code.claude.com/docs/en/legal-and-compliance",
        api_key_provider="anthropic",
    )


class GeminiCliProvider(BlockedCliProvider):
    id = "gemini_cli"
    label = "Google account via Gemini CLI"
    description = "Not offered: Google's Gemini CLI terms forbid third-party software using its Google sign-in."
    info = CliInfo(
        binary="gemini",
        app_name="Gemini CLI",
        install_url="https://geminicli.com",
        install_command="npm install -g @google/gemini-cli",
        sign_in_command="gemini",
        subscription_allowed=False,
        terms_note=(
            "Google's Gemini CLI terms call third-party software using the services behind Gemini CLI "
            "with its Google-account sign-in a violation, and accounts have been suspended for it. "
            "Use a Gemini API key from Google AI Studio instead."
        ),
        terms_url="https://geminicli.com/docs/resources/tos-privacy",
        api_key_provider="gemini",
    )


for _p in (CodexCliProvider(), ClaudeCliProvider(), GeminiCliProvider()):
    register(_p)
