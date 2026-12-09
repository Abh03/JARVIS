"""Voice-only binding to the exact email whose subject/body finished playing."""
from __future__ import annotations
import re
from .voice_prompts import normalized


def confirms_email(text):
    return normalized(text) in {'confirm send email','confirm send the email','confirm send this email'}


def email_preview_text(subject,body):
    return 'Subject: '+(subject or 'No subject')+'\nBody: '+body


class VoiceEmailReview:
    def __init__(self):self.operation_id=None
    def clear(self):self.operation_id=None
    def arm(self,ident,playback):
        self.clear()
        if re.fullmatch(r'[a-f0-9]{32}',ident or '') and getattr(playback,'playback_status',None)=='completed':
            self.operation_id=ident
    def consume(self):
        ident=self.operation_id;self.clear()
        return 'confirm gmail '+ident if ident else None
