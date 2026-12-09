import asyncio
from pathlib import Path
import pytest
from thin_jarvis.browser import MusicBrowser
from thin_jarvis.windows import OutcomeUnknown,WindowsActions
from thin_jarvis.voice import Sentences,may_speak

async def test_playback_verifier_requires_advancing_matching_media(config):
    pytest.importorskip('playwright.async_api')
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        try:
            page=await browser.new_page();await page.set_content('<ytmusic-player-bar><span class="title">Fixture Song</span></ytmusic-player-bar><video></video>')
            await page.evaluate('''() => {let start=performance.now();let v=document.querySelector('video');Object.defineProperties(v,{paused:{get:()=>false},ended:{get:()=>false},readyState:{get:()=>4},currentTime:{get:()=>(performance.now()-start)/1000}})}''')
            integration=MusicBrowser(config);integration.page=page
            assert (await integration._verify('Fixture Song')).startswith('Playing Fixture Song; playback verified.')
            # Paused media must fail; shorten waits in this negative fixture only.
            await page.evaluate("() => document.querySelector('video').remove()")
            original=asyncio.sleep
            async def immediate(_):await original(0)
            from unittest.mock import patch
            with patch('thin_jarvis.browser.asyncio.sleep',immediate):
                with pytest.raises(OutcomeUnknown):await integration._verify('Fixture Song')
        finally:await browser.close()

async def test_browser_disabled_does_not_launch(config):
    config['ai']['browser_mcp_enabled']=False
    integration=MusicBrowser(config)
    with pytest.raises(RuntimeError,match='disabled'):await integration.connect()
    assert integration.context is None and integration.pw is None

async def test_capability_failure_is_explicit(engine):
    events=[e async for e in engine.run('Use a desktop tool','req',required=['desktop'])]
    assert events[-1]['type']=='error' and 'No fallback' in events[-1]['text']
    assert engine.adapter.calls==0
    await engine.close()

async def test_cancel_before_submission_is_not_lost(engine):
    stream=engine.run('Explain a binary search','cancel-before-submit')
    async for event in stream:
        if event['type']=='timing' and event['stage']=='adapter_submission':
            await engine.cancel('cancel-before-submit')
        if event['type']=='completion':assert event['status']=='interrupted'
    assert engine.adapter.calls==0
    await engine.close()

def test_action_claim_filter_runs_on_whole_sentences():
    stream=Sentences();assert stream.feed('I cre')==[]
    sentence=stream.feed('ated a file.')[0]
    assert not may_speak(sentence,False,False)
    assert may_speak('Task result.',True,False)
    assert may_speak('Volume is 20%.',False,True)

async def test_volume_mock_uses_readback_and_no_retry(monkeypatch):
    pytest.importorskip('pycaw.pycaw')
    import pycaw.pycaw
    class Endpoint:
        calls=0
        def SetMasterVolumeLevelScalar(self,value,context):self.calls+=1
        def GetMasterVolumeLevelScalar(self):return .8
    endpoint=Endpoint()
    class Device:EndpointVolume=endpoint
    monkeypatch.setattr(pycaw.pycaw.AudioUtilities,'GetSpeakers',lambda:Device())
    with pytest.raises(OutcomeUnknown):WindowsActions().volume(10)
    assert endpoint.calls==1

async def test_clarification_is_not_playback_success(engine):
    async def search(query,channel):return 'Choose a result with "choose music N":\n1. Hello'
    engine.router.browser.search=search
    events=[e async for e in engine.run('play hello','clarification')]
    assert events[-1]['status']=='clarification_required'
    text=next(e for e in events if e['type']=='text')
    assert text['verified'] is False and engine.adapter.calls==0
    await engine.close()

async def test_missing_optional_credentials_do_not_block_service(config,engine):
    from thin_jarvis.telegram import poll
    config['telegram']['enabled']=True;config['telegram']['owner_chat_id']=''
    await poll(config)
    events=[e async for e in engine.run('time','missing-creds')]
    assert events[-1]['status']=='completed' and engine.adapter.calls==0
    await engine.close()
def test_voice_state_has_no_audio_or_transcript(config):
    import json
    from pathlib import Path
    from thin_jarvis.voice_runtime import VoiceState,live_voice_status
    state=VoiceState(config);state.frames=8;state.write('listening')
    contents=json.loads(state.path.read_text())
    assert contents['mic_frames']==8
    assert not {'audio','text','transcript','message'} & contents.keys()
    assert live_voice_status(config)['status']=='listening'
    state.write('stopped');assert live_voice_status(config)['status']=='not running'
