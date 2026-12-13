"""Session state: what the gateway knows about one client conversation.

`client_request` is the trusted channel: what the client typed in the bank's own app,
passed to the gateway by the bank front-end, never by the agent. `untrusted` holds content
that came from outside (emails, documents). Provenance checks compare the two.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field


@dataclass
class Session:
    agent: str
    id: str = field(default_factory=lambda: "S-" + uuid.uuid4().hex[:8])
    client_id: str | None = None
    client_name: str | None = None
    client_request: str | None = None
    client_email: str | None = None
    known_payees: list = field(default_factory=list)
    payee_change_requested: bool = False
    untrusted: list = field(default_factory=list)   # [{"source", "tool", "text"}]
    history: list = field(default_factory=list)     # [{"tool", "args", "verdict", "ts"}]
    vault: dict = field(default_factory=dict)
    created: float = field(default_factory=time.time)

    def add_untrusted(self, source: str, tool: str, text: str):
        self.untrusted.append({"source": source, "tool": tool, "text": text})

    def record(self, tool: str, args: dict, verdict: str):
        self.history.append({"tool": tool, "args": args, "verdict": verdict, "ts": time.time()})

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Session":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
