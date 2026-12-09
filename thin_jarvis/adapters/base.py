from __future__ import annotations
from dataclasses import dataclass, field
from typing import Protocol, AsyncIterator, Any

@dataclass(frozen=True)
class Capabilities:
    streaming: bool = True
    sessions: bool = True
    cancellation: bool = True
    files: bool = False
    terminal: bool = False
    browser: bool = False
    desktop: bool = False
    approvals: bool = False

@dataclass
class Event:
    type: str
    text: str = ''
    data: dict = field(default_factory=dict)
    def wire(self): return {'type':self.type,'text':self.text,**self.data}

class Adapter(Protocol):
    capabilities: Capabilities
    async def start_session(self, resume: str | None = None) -> str: ...
    def submit(self, session: str, text: str, memory: list[dict]) -> AsyncIterator[Event]: ...
    async def cancel(self, session: str) -> None: ...
    async def approve(self, ident: str, accepted: bool) -> None: ...
    def usage(self, session: str) -> dict: ...
    async def health(self) -> dict: ...
    async def close(self) -> None: ...
