"""Exact local command grammar. Never executes speech as code or a shell string."""
import re

ONES = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(), range(20)))
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))

def number(text):
    text = text.strip().replace('-', ' ')
    if text.isdigit(): return int(text)
    if text in ONES: return ONES[text]
    words = text.split()
    if len(words) in {1, 2} and words[0] in TENS:
        if len(words) == 1: return TENS[words[0]]
        if words[1] in ONES and 0 < ONES[words[1]] < 10: return TENS[words[0]] + ONES[words[1]]
    if text in {'a', 'an'}: return 1
    raise ValueError('Use a number from zero to ninety nine, or digits.')

def duration(text):
    parts = re.findall(r'([a-z\d -]+?)\s+(seconds?|minutes?|hours?)(?:\s+and\s+|\s+|$)', text)
    # Reconstruct through an anchored grammar so trailing words cannot be ignored.
    pattern = r'([a-z\d -]+?)\s+(seconds?|minutes?|hours?)'
    remaining = re.sub(pattern, '', text).replace('and', '').strip()
    if not parts or remaining: raise ValueError('Use a duration such as five minutes or 1 hour and 30 minutes.')
    total = sum(number(n) * {'second': 1, 'minute': 60, 'hour': 3600}[u.rstrip('s')] for n, u in parts)
    if not 1 <= total <= 86400: raise ValueError('Timers must be between one second and 24 hours.')
    return total

def match_local(t, c):
    """Return a route or None. Called before generic AI/app routing."""
    t = re.sub(r'^please\s+|\s+please$', '', t)
    from .extended_commands import match_extended,app_name
    extended=match_extended(t,c)
    if extended:return extended
    simple = {
        **{phrase: ('listening-mode', True) for phrase in (
            'keep listening', 'keep listening to me', 'stay alert', 'stay active',
            'stay listening', 'start active listening', 'enable active listening',
            'start continuous listening', 'keep your ears open')},
        **{phrase: ('listening-mode', False) for phrase in (
            'stop active listening', 'disable active listening',
            'stop continuous listening', 'go to standby', 'return to standby',
            'wake word mode')},
        'stop listening': ('wake-disable', None),
        'lock screen': ('desktop', 'lock'), 'lock my screen': ('desktop', 'lock'),
        'lock the screen': ('desktop', 'lock'), 'lock my laptop': ('desktop', 'lock'),
        'show desktop': ('desktop', 'show'), 'show the desktop': ('desktop', 'show'),
        'take a screenshot': ('desktop', 'screenshot'), 'take screenshot': ('desktop', 'screenshot'),
        'screenshot': ('desktop', 'screenshot'), 'capture my screen': ('desktop', 'screenshot'),
        'battery': ('system', 'battery'), 'battery status': ('system', 'battery'),
        'battery percentage': ('system', 'battery'), 'what is my battery percentage': ('system', 'battery'),
        'am i charging': ('system', 'battery'), 'system info': ('system', 'info'),
        'system information': ('system', 'info'), 'show system info': ('system', 'info'),
        'cpu usage': ('system', 'cpu'), 'memory usage': ('system', 'memory'),
        'ram usage': ('system', 'memory'), 'disk space': ('system', 'disk'),
        'free disk space': ('system', 'disk'), 'system uptime': ('system', 'uptime'),
        'brightness': ('brightness', ('read', None)), 'brightness status': ('brightness', ('read', None)),
        'list timers': ('timer', ('list', None)), 'show timers': ('timer', ('list', None)),
        'timer status': ('timer', ('list', None)), 'cancel timer': ('timer', ('cancel', 'latest')),
        'cancel my timer': ('timer', ('cancel', 'latest')), 'cancel all timers': ('timer', ('cancel', 'all')),
        'cancel device shutdown': ('power', 'cancel'), 'cancel device restart': ('power', 'cancel'),
        'device power status': ('power', 'status'),
    }
    if t in simple: return simple[t]
    for control in ('volume', 'brightness'):
        if m := re.fullmatch(rf'(?:turn (?:the )?)?{control} (up|down)(?: (?:by )?(.+?)(?: percent|%)?)?', t):
            return (control + '-step', (1 if m[1] == 'up' else -1) * (number(m[2]) if m[2] else 10))
        if m := re.fullmatch(rf'(?:increase|raise|decrease|lower) (?:the )?{control}(?: by (.+?)(?: percent|%)?)?', t):
            return (control + '-step', (-1 if t.startswith(('decrease', 'lower')) else 1) * (number(m[1]) if m[1] else 10))
        if m := re.fullmatch(rf'(?:set )?(?:the )?{control}(?: to)? (.+?)(?: percent|%)?', t):
            return (control, ('set', number(m[1]))) if control == 'brightness' else ('volume', number(m[1]))
    if m := re.fullmatch(r'(?:set|start) (?:a |an |the )?timer (?:for )?(.+)', t):
        return ('timer', ('start', duration(m[1])))
    if m := re.fullmatch(r'cancel timer (\d+)', t): return ('timer', ('cancel', m[1]))
    if m := re.fullmatch(r'(restart|shut down|shutdown) (?:the|my) (?:device|laptop|computer)', t):
        return ('power', 'restart' if m[1] == 'restart' else 'shutdown')
    # Keep the existing media-pause and speech-cancellation meanings of stop.
    if re.fullmatch(r'stop (?:(?:(?:the|my|current) )?(?:music|media|video|song|playback)|talking)',t):
        return None
    if m := re.fullmatch(r'(?:close|stop) (?:the|my) (.+?) (?:app|application)', t):
        return ('close-app', app_name(m[1],c))
    if m := re.fullmatch(r'(?:close|stop) (.+)', t):
        name=app_name(m[1],c)
        # Exact configured names only; trailing words never close a partial match.
        if name in c['apps']:return ('close-app', name)
        return ('local-help', None)
    if m := re.fullmatch(r'open (?:project )?(.+?) in (?:vs code|vscode|visual studio code)', t):
        return ('vscode', m[1])
    if m := re.fullmatch(r'open project (.+)', t): return ('vscode', m[1])
    # Short/ambiguous power and close phrases must not fall through to the LLM.
    if re.match(r'^(?:restart|reboot|shut\s*down|power off|turn off|close|exit|quit)\b', t):
        return ('local-help', None)
    return None
