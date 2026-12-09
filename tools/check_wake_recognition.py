from pathlib import Path
import audioop,json,tempfile,wave
import comtypes
from comtypes.client import CreateObject
from vosk import Model,KaldiRecognizer,SetLogLevel
from thin_jarvis.config import load
from thin_jarvis.router import Router
c=load();SetLogLevel(-1);model=Model(c['voice']['wake_model']);results=[];comtypes.CoInitialize()
try:
 with tempfile.TemporaryDirectory(prefix='thin-wake-test-') as d:
  for phrase in ['Jarvis','pause music','Thank you Jarvis']:
   path=Path(d)/'synthetic.wav';speaker=CreateObject('SAPI.SpVoice');stream=CreateObject('SAPI.SpFileStream');stream.Open(str(path),3);speaker.AudioOutputStream=stream;speaker.Speak(phrase);stream.Close()
   with wave.open(str(path),'rb') as f:rate=f.getframerate();width=f.getsampwidth();channels=f.getnchannels();audio=f.readframes(f.getnframes())
   if channels==2:audio=audioop.tomono(audio,width,.5,.5)
   if width!=2:audio=audioop.lin2lin(audio,width,2)
   if rate!=16000:audio,_=audioop.ratecv(audio,2,1,rate,16000,None)
   recognizer=KaldiRecognizer(model,16000,'["jarvis", "thank you jarvis", "goodbye jarvis", "stop", "cancel", "stop talking", "[unk]"]') if phrase!='pause music' else KaldiRecognizer(model,16000)
   recognizer.AcceptWaveform(audio+bytes(32000));text=json.loads(recognizer.FinalResult())['text'];results.append({'synthetic_phrase':phrase,'recognized':text})
   assert phrase.casefold() in text,(phrase,text)
 assert Router(c,None).route(results[1]['recognized'])==('media','pause')
 from thin_jarvis.voice_prompts import is_stop_phrase
 assert is_stop_phrase(results[2]['recognized'])
 report={'synthetic_recognition':results,'pause_route':['media','pause'],'ai_calls':0,'microphone_used':False,'physical_media_action_performed':False}
 (Path(c['service']['state_dir'])/'wake-recognition-check.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
finally:comtypes.CoUninitialize()
