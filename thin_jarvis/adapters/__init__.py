from .base import Adapter,Capabilities,Event
from .fake import FakeAdapter
from .codex import CodexAdapter

def create(config):
    name=config['ai']['adapter']
    if name=='fake': return FakeAdapter(config)
    if name=='codex': return CodexAdapter(config)
    raise ValueError(f'Unsupported adapter {name}; no fallback')
