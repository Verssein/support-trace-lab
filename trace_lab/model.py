"""A small client for OpenAI-compatible chat completions, with a budget."""

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

RETRY = {408, 409, 429, 500, 502, 503, 504, 529}
REFUSED = {401, 402, 403, 404}


class BudgetSpent(Exception):
    """The run has used the money it was allowed to use."""


class ModelError(Exception):
    """The provider gave no usable answer."""


class Refused(ModelError):
    """The key, the plan or the model is not accepted. Asking again would not help."""


@dataclass
class Budget:
    """Counts what the provider reports. Several workers share it, so a run can end slightly above the limit."""

    limit_usd: float
    input_usd_per_million: float
    output_usd_per_million: float
    input_tokens: int = 0
    output_tokens: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def spent_usd(self) -> float:
        return (self.input_tokens * self.input_usd_per_million + self.output_tokens * self.output_usd_per_million) / 1e6

    def add(self, usage: dict[str, Any]) -> None:
        with self._lock:
            self.input_tokens += int(usage["prompt_tokens"])
            self.output_tokens += int(usage["completion_tokens"])

    def check(self) -> None:
        if self.spent_usd >= self.limit_usd:
            raise BudgetSpent(f"Spent ${self.spent_usd:.2f} of ${self.limit_usd:.2f}.")


@dataclass
class ChatModel:
    base_url: str
    name: str
    api_key: str = field(repr=False)
    budget: Budget
    timeout: float = 120
    tries: int = 5
    first_wait: float = 2
    session_header: str | None = None
    headers: dict[str, str] = field(default_factory=dict)

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], session: str) -> dict[str, Any]:
        """Returns the assistant's message. Some providers want an id that stays the same during a conversation."""
        body = json.dumps({"model": self.name, "messages": messages, "tools": tools, "max_tokens": 8000})
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body.encode(),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "support-trace-lab/1.0",
                **self.headers,
                **({self.session_header: session} if self.session_header else {}),
            },
        )
        problem = ""
        for attempt in range(self.tries):
            if attempt:
                time.sleep(self.first_wait * 2 ** (attempt - 1))
            self.budget.check()
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    answer = json.load(response)
                # A provider that does not report usage cannot be kept within a budget.
                self.budget.add(answer["usage"])
                message: dict[str, Any] = answer["choices"][0]["message"]
                return message
            except urllib.error.HTTPError as error:
                problem = f"HTTP {error.code}: {error.read(800).decode(errors='replace')}"
                if error.code in REFUSED:
                    raise Refused(self._safe(problem)) from None
                if error.code not in RETRY:
                    break
            except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                problem = f"{type(error).__name__}: {error}"
        raise ModelError(self._safe(problem))

    def _safe(self, text: str) -> str:
        """Providers sometimes repeat the key in an error, and errors are recorded."""
        return text.replace(self.api_key, "[key]")
