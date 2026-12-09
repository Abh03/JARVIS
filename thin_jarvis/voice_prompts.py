"""Local prompt phrases reused from the original JARVIS; no Gateway imports."""
from pathlib import Path
import random,re

DONE_REPLY = 'Done, sir.'
# TODO: When ElevenLabs credits are available, download the fixed completion MP3
# to <voice.recordings_dir>/Completion replies/done-sir.mp3. prompt_path will use
# it automatically; until then kind='completion' uses offline SAPI, not cloud TTS.

SLEEP_REPLY = ("Of course, sir. I'll be here when you need me.",
 "My pleasure, sir. Just say my name when you're ready.",
 'Certainly, sir. Speak soon.',
 "You're welcome, sir. I'll be right here.",
 'Anytime, sir. Call me when you need a hand.',
 'Of course. Take care, sir.',
 'Happy to help, sir. Until next time.',
 "Very good, sir. I'll be here.")

COMMAND_ACKNOWLEDGMENTS = ("Certainly, sir. I'll let you know how it goes.",
 'Right away, sir.',
 "Very good, sir. I'll get back to you shortly.",
 "I'm on it, sir.",
 "Understood, sir. I'll get started.",
 'Of course, sir. Give me a moment.',
 'Leave it with me, sir.',
 "I'll get right to it, sir.",
 "I've got your request, sir.",
 'Consider it underway, sir.',
 "Right then, sir. I'll see to it.",
 "Sure thing, sir. I'll report back.")

QUESTION_ACKNOWLEDGMENTS = ('One moment, sir.',
 'Just a moment, sir.',
 'Give me a moment to check, sir.',
 'Let me look into that, sir.',
 "I'll have an answer for you shortly, sir.")

REPEAT_PROMPTS = ("I didn't catch that, sir. Could you please say it again?",
 "I couldn't make that out, sir. Would you repeat the command?",
 "That didn't come through clearly, sir. Could you try again?",
 "I didn't understand that, sir. Could you repeat what you'd like me to do?",
 "I couldn't make that out. Could you say it again?",
 "I didn't quite catch that. Could you repeat what you'd like me to do?",
 'I only caught part of that, sir. Could you repeat the whole command?',
 'Could you run that by me again, sir? I missed what you wanted me to do.')


def normalized(text):return ' '.join(re.findall(r"[a-z0-9]+",text.casefold()))

def spoken_text(text):
    """Never speak our wake word, including in AI answers and quoted content.

    Only the playback text changes; original answers, email bodies and paths stay
    intact in the text client. Underscores in paths/tool names count as separators.
    """
    return re.sub(r'(?i)(?<![a-z])jarvis(?![a-z])','assistant',text)

def is_stop_phrase(text):
    return normalized(text) in {'thank you jarvis','goodbye jarvis','stop','cancel','stop talking'}

def prompt_path(root,text):
    groups={'Completion replies':(DONE_REPLY,),'Wake greetings/General':('Yes Sir?',),'Stop replies':SLEEP_REPLY,'Command acknowledgments':COMMAND_ACKNOWLEDGMENTS,'Question acknowledgments':QUESTION_ACKNOWLEDGMENTS,'Repeat prompts':REPEAT_PROMPTS}
    filename='-'.join(re.findall(r'[a-z0-9]+',text.casefold().replace("'",'')))+'.mp3'
    for folder,phrases in groups.items():
        if text in phrases:
            path=Path(root)/folder/filename
            return path if path.is_file() else None
    return None

class Prompts:
    def __init__(self):self.last={}
    def choose(self,kind,text=''):
        question=normalized(text).split(' ')[:1]
        options=SLEEP_REPLY if kind=='goodbye' else REPEAT_PROMPTS if kind=='repeat' else (QUESTION_ACKNOWLEDGMENTS if question and question[0] in {'what','who','where','why','when','how','which'} else COMMAND_ACKNOWLEDGMENTS)
        if kind not in {'goodbye','repeat'}:options=tuple(p for p in options if len(p.split())<=8)
        candidates=[p for p in options if p!=self.last.get(kind)] or list(options)
        result=random.choice(candidates);self.last[kind]=result;return result
