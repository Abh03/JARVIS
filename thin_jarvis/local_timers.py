"""Service-owned, monotonic, in-memory timers with an offline audible alert."""
import asyncio
import time
import logging

class LocalTimers:
    def __init__(self, alert):
        self.alert = alert
        self.entries = {}
        self.sequence = 0
        self.last_alert = ''

    async def command(self, action, value):
        if action == 'start':
            if not isinstance(value, int) or not 1 <= value <= 86400: raise ValueError('Invalid timer duration.')
            if len(self.entries) >= 20: raise ValueError('At most twenty timers may run at once.')
            self.sequence += 1
            ident = str(self.sequence)
            task = asyncio.create_task(self._wait(ident, value))
            self.entries[ident] = (time.monotonic() + value, task)
            return f'Timer {ident} set for {value} seconds. Keep me running for the alert.'
        if action == 'list':
            active='\n'.join(f'Timer {i}: {max(0, round(end-time.monotonic()))} seconds remaining.' for i, (end, _) in self.entries.items()) or 'No active timers.'
            return active + (' ' + self.last_alert if self.last_alert else '')
        if action == 'cancel':
            if value == 'latest': value = next(reversed(self.entries), None)
            ids = list(self.entries) if value == 'all' else [str(value)]
            found = [i for i in ids if i in self.entries]
            for i in found: self.entries.pop(i)[1].cancel()
            return f'Cancelled {len(found)} timer(s).' if found else 'No matching active timer.'
        raise ValueError('Unknown timer command.')

    async def _wait(self, ident, seconds):
        try:
            await asyncio.sleep(seconds)
            await asyncio.to_thread(self.alert, ident)
            self.last_alert=f'Timer {ident} finished; offline alert played.'
        except asyncio.CancelledError:
            raise
        except Exception:
            self.last_alert=f'Timer {ident} finished, but its audible alert failed.'
            logging.getLogger(__name__).warning('Local timer alert failed; no automatic retry.')
        finally:
            self.entries.pop(ident, None)

    async def close(self):
        tasks = [task for _, task in self.entries.values()]
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.entries.clear()
