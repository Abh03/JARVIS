package com.jarvis.mobile;

import android.app.*;
import android.content.*;
import android.media.*;
import android.os.*;
import android.telephony.*;
import android.speech.tts.*;
import org.vosk.Model;
import org.vosk.Recognizer;
import org.json.JSONObject;
import java.io.*;
import java.nio.*;
import java.util.*;
import java.util.concurrent.*;

public class VoiceService extends Service {
    public static volatile String status="Stopped";
    public static volatile boolean running=false;
    volatile boolean alive, callActive, ttsReady;
    volatile AudioRecord recorder;
    volatile String activeId;
    volatile CountDownLatch utterance;
    volatile HttpState httpState=HttpState.IDLE;
    enum HttpState {IDLE,WAITING}
    Handler main=new Handler(Looper.getMainLooper());
    TextToSpeech tts;
    AudioManager audio;
    TelephonyManager phone;
    PhoneStateListener phoneListener;
    PowerManager.WakeLock wakeLock;
    Thread worker;
    AudioFocusRequest focus;
    volatile boolean focusLost;

    @Override public void onCreate(){
        super.onCreate();alive=true;running=true;
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("listening","JARVIS microphone",NotificationManager.IMPORTANCE_LOW));
        show("Starting offline wake listener");
        audio=getSystemService(AudioManager.class);
        focus=new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
            .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setOnAudioFocusChangeListener(change->{
                if(change==AudioManager.AUDIOFOCUS_LOSS || change==AudioManager.AUDIOFOCUS_LOSS_TRANSIENT){focusLost=true; interruptAudio();}
            },main).build();
        phone=getSystemService(TelephonyManager.class);
        phoneListener=new PhoneStateListener(){@Override public void onCallStateChanged(int state,String number){
            callActive=state!=TelephonyManager.CALL_STATE_IDLE;
            if(callActive){show("Paused for phone call");interruptAudio();}
        }};
        phone.listen(phoneListener,PhoneStateListener.LISTEN_CALL_STATE);
        tts=new TextToSpeech(this,result->{
            if(result==TextToSpeech.SUCCESS){
                int available=tts.setLanguage(Locale.US);
                if(available!=TextToSpeech.LANG_MISSING_DATA && available!=TextToSpeech.LANG_NOT_SUPPORTED){
                    for(Voice voice:tts.getVoices())if(voice.getLocale().equals(Locale.US)&&!voice.isNetworkConnectionRequired()){tts.setVoice(voice);break;}
                    tts.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
                    ttsReady=true;
                }
            }
        });
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener(){
            public void onStart(String id){}
            public void onDone(String id){CountDownLatch latch=utterance;if(latch!=null)latch.countDown();}
            public void onError(String id){CountDownLatch latch=utterance;if(latch!=null)latch.countDown();}
        });
        wakeLock=getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"jarvis:offline-wake");
        wakeLock.acquire();
        worker=new Thread(this::runVoice,"jarvis-offline-listener");worker.start();
    }
    @Override public int onStartCommand(Intent i,int flags,int startId){
        if(i!=null&&"STOP".equals(i.getAction()))stopSelf();
        return START_NOT_STICKY;
    }
    void show(String text){
        status=text;
        Intent stop=new Intent(this,VoiceService.class).setAction("STOP");
        PendingIntent pending=PendingIntent.getService(this,1,stop,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent open=PendingIntent.getActivity(this,2,new Intent(this,MainActivity.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification n=new Notification.Builder(this,"listening").setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("JARVIS Mobile").setContentText(text).setContentIntent(open).setOngoing(true)
            .addAction(new Notification.Action.Builder(null,"Stop",pending).build()).build();
        startForeground(1,n);
    }
    void interruptAudio(){
        AudioRecord r=recorder;if(r!=null)try{r.stop();}catch(Exception ignored){}
        if(tts!=null)tts.stop();
        CountDownLatch latch=utterance;if(latch!=null)latch.countDown();
        releaseRoute();
    }
    void releaseRoute(){
        if(audio==null)return;
        try{audio.clearCommunicationDevice();audio.setMode(AudioManager.MODE_NORMAL);audio.abandonAudioFocusRequest(focus);}catch(Exception ignored){}
    }
    void selectRoute(){
        audio.setMode(AudioManager.MODE_IN_COMMUNICATION);
        for(AudioDeviceInfo device:audio.getAvailableCommunicationDevices()){
            if(device.getType()==AudioDeviceInfo.TYPE_BLUETOOTH_SCO||device.getType()==AudioDeviceInfo.TYPE_BLE_HEADSET){
                audio.setCommunicationDevice(device);break;
            }
        }
    }
    AudioRecord openRecorder() throws Exception {
        selectRoute();
        Thread.sleep(350);
        if(callActive||!alive)throw new InterruptedException();
        int min=AudioRecord.getMinBufferSize(16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT);
        AudioRecord r=new AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_COMMUNICATION)
            .setAudioFormat(new AudioFormat.Builder().setSampleRate(16000).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_IN_MONO).build())
            .setBufferSizeInBytes(Math.max(min,12800)).build();
        if(r.getState()!=AudioRecord.STATE_INITIALIZED){r.release();throw new IOException("Microphone unavailable");}
        recorder=r;r.startRecording();return r;
    }
    void closeRecorder(){
        AudioRecord r=recorder;recorder=null;
        if(r!=null){try{r.stop();}catch(Exception ignored){}r.release();}
    }
    String routeName(){
        AudioDeviceInfo device=recorder==null?null:recorder.getRoutedDevice();
        return device==null?"routing pending":device.getProductName().toString();
    }
    void copyAssets(String asset,File target) throws IOException {
        String[] children=getAssets().list(asset);
        if(children!=null&&children.length>0){
            if(!target.exists()&&!target.mkdirs())throw new IOException("Cannot prepare speech model");
            for(String name:children)copyAssets(asset+"/"+name,new File(target,name));
        }else{
            try(InputStream in=getAssets().open(asset);OutputStream out=new FileOutputStream(target)){
                byte[] buffer=new byte[32768];int n;while((n=in.read(buffer))!=-1)out.write(buffer,0,n);
            }
        }
    }
    void say(String text) throws InterruptedException {
        if(!alive||callActive)return;
        show("Speaking");
        utterance=new CountDownLatch(1);
        String spoken=text.length()>1800?text.substring(0,1800)+". More details are available on the computer.":text;
        main.post(()->{if(tts.speak(spoken,TextToSpeech.QUEUE_FLUSH,null,"reply") == TextToSpeech.ERROR)utterance.countDown();});
        utterance.await(120,TimeUnit.SECONDS);
        if(tts!=null)tts.stop();
        Thread.sleep(400);
    }
    byte[] capture() throws Exception {
        AudioRecord r=openRecorder();
        show("Listening for command · "+routeName());
        ByteArrayOutputStream pcm=new ByteArrayOutputStream();
        byte[] buffer=new byte[3200];
        int frames=0,lastSpeech=-1,speechFrames=0;
        double noise=120;
        try{
            while(alive&&!callActive&&!focusLost&&frames<220){ // at most 22 seconds
                int n=r.read(buffer,0,buffer.length);
                if(n<=0)throw new IOException("Microphone interrupted");
                pcm.write(buffer,0,n);
                double power=0;
                for(int j=0;j+1<n;j+=2){int s=(short)((buffer[j]&255)|(buffer[j+1]<<8));power+=(double)s*s;}
                double rms=Math.sqrt(power/(n/2));
                if(rms>Math.max(350,noise*2.8)){lastSpeech=frames;speechFrames++;}
                else if(lastSpeech<0)noise=noise*0.95+Math.min(rms,500)*0.05;
                frames++;
                if(lastSpeech>=0&&frames-lastSpeech>15)break;
                if(lastSpeech<0&&frames>=80)return null;
            }
            if(!alive||callActive||focusLost||speechFrames<3)return null;
            return wav(pcm.toByteArray());
        }finally{closeRecorder();}
    }
    static byte[] wav(byte[] pcm){
        ByteBuffer b=ByteBuffer.allocate(44+pcm.length).order(ByteOrder.LITTLE_ENDIAN);
        b.put(new byte[]{'R','I','F','F'}).putInt(36+pcm.length).put(new byte[]{'W','A','V','E','f','m','t',' '})
            .putInt(16).putShort((short)1).putShort((short)1).putInt(16000).putInt(32000).putShort((short)2).putShort((short)16)
            .put(new byte[]{'d','a','t','a'}).putInt(pcm.length).put(pcm);return b.array();
    }
    void runVoice(){
        Model model=null;
        try{
            File root=new File(getFilesDir(),"wake-model-v1");File marker=new File(root,"ready");
            if(!marker.exists()){show("Preparing offline model on this phone");copyAssets("model",root);marker.createNewFile();}
            model=new Model(root.getAbsolutePath());
            for(int i=0;i<100&&!ttsReady&&alive;i++)Thread.sleep(100);
            if(!ttsReady)throw new IOException("English speech voice is unavailable");
            while(alive){
                if(callActive){closeRecorder();releaseRoute();Thread.sleep(500);continue;}
                focusLost=false;
                try(Recognizer wake=new Recognizer(model,16000,"[\"jarvis\",\"stop listening\",\"[unk]\"]")){
                    AudioRecord r=openRecorder();show("Say Jarvis · "+routeName());
                    byte[] buffer=new byte[3200];boolean activated=false;
                    while(alive&&!callActive&&!activated){
                        int n=r.read(buffer,0,buffer.length);
                        if(n<=0){if(callActive||!alive)break;throw new IOException("Microphone interrupted");}
                        boolean done=wake.acceptWaveForm(buffer,n);
                        JSONObject result=new JSONObject(done?wake.getResult():wake.getPartialResult());
                        String heard=result.optString(done?"text":"partial","");
                        if(heard.equals("stop listening")){alive=false;break;}
                        activated=heard.equals("jarvis");
                    }
                    closeRecorder();
                    if(!alive||callActive||!activated)continue;
                    if(audio.requestAudioFocus(focus)!=AudioManager.AUDIOFOCUS_REQUEST_GRANTED){show("Audio is busy; waiting");Thread.sleep(2000);continue;}
                    say("Yes?");
                    byte[] command=capture();
                    if(command==null){if(!callActive&&!focusLost)say("Please say Jarvis and try again.");continue;}
                    if(!alive||callActive||focusLost)continue;
                    activeId=UUID.randomUUID().toString();httpState=HttpState.WAITING;show("Computer is working · Stop cancels");
                    JSONObject reply;
                    try{reply=Connection.request(this,"/voice",command,"audio/wav",activeId);}
                    catch(Exception failure){reply=new JSONObject().put("text","Connection interrupted. Check the computer before repeating that command.");}
                    finally{httpState=HttpState.IDLE;activeId=null;}
                    if(alive&&!callActive)say(reply.optString("text","No verified response."));
                }finally{closeRecorder();audio.abandonAudioFocusRequest(focus);}
            }
        }catch(Exception error){
            status="Listener stopped ("+error.getClass().getSimpleName()+"). Check permissions, English speech voice and microphone, then start again.";
        }finally{
            closeRecorder();releaseRoute();if(model!=null)model.close();
            main.post(()->stopSelf());
        }
    }
    @Override public void onDestroy(){
        alive=false;running=false;
        String cancelId=activeId;
        if(cancelId!=null)new Thread(()->{try{Connection.request(this,"/cancel",new byte[0],"application/json",cancelId);}catch(Exception ignored){}}).start();
        interruptAudio();
        if(phone!=null&&phoneListener!=null)phone.listen(phoneListener,PhoneStateListener.LISTEN_NONE);
        if(tts!=null)tts.shutdown();
        if(wakeLock!=null&&wakeLock.isHeld())wakeLock.release();
        if(!status.startsWith("Listener stopped"))status="Stopped";
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
    @Override public IBinder onBind(Intent i){return null;}
}
