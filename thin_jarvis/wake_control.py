"""Persist the owner's wake-listening preference without stopping the service."""
from pathlib import Path


def disable_wake(config):
    root=Path(config['service']['state_dir'])
    root.mkdir(parents=True,exist_ok=True)
    # Both the voice supervisor and runtime watcher honor this marker. The voice
    # launcher / dashboard Wake On control explicitly removes it when re-enabled.
    (root/'wake-disabled').write_text('disabled by owner command',encoding='utf-8')
