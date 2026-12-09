"""Feedback for local commands; only verified, completed actions get a done cue."""

def local_feedback(kind, arg, result):
    if kind in {'window','folder','display','browser-key'}:return 'quiet'
    if kind in {'keyboard','app-audio'}:return 'done'
    if kind=='audio-output':return 'done' if arg[0]=='switch' else 'answer'
    if kind in {'volume', 'volume-step', 'mute', 'remember', 'forget', 'routine'}:
        return 'done'
    if kind == 'desktop': return 'done' if arg == 'screenshot' else 'quiet'
    if kind == 'media': return 'done' if arg == 'pause' else 'quiet'
    if kind in {'app', 'project', 'vscode', 'close-app'}:
        # A missing window/declined operation needs its actual explanation.
        return 'answer' if result.startswith('No ') else 'quiet'
    if kind in {'brightness', 'brightness-step'}:
        return 'answer' if kind == 'brightness' and arg[0] == 'read' else 'quiet'
    if kind in {'music', 'playlist', 'choose'}: return 'quiet'
    if kind == 'timer' and arg[0] != 'list':
        return 'done' if result.startswith(('Timer ', 'Cancelled ')) else 'answer'
    if kind == 'power' and arg == 'cancel':
        return 'done' if result.startswith('Pending device power action cancelled') else 'answer'
    # Keep factual answers, clarification and the power cancellation instructions.
    return 'answer'
