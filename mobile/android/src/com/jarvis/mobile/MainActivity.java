package com.jarvis.mobile;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.provider.Settings;
import android.graphics.Color;
import android.text.InputType;
import android.view.View;
import android.widget.*;
import java.util.ArrayList;

public class MainActivity extends Activity {
    EditText address, token;
    TextView status;
    Handler handler=new Handler();
    Runnable refresh= new Runnable(){public void run(){
        status.setText(VoiceService.status);
        handler.postDelayed(this,1000);
    }};
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        ScrollView scroll=new ScrollView(this);
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(1);layout.setPadding(36,40,36,40);
        scroll.addView(layout);setContentView(scroll);
        TextView heading=new TextView(this);heading.setText("JARVIS Mobile");heading.setTextSize(30);layout.addView(heading);
        label(layout,"Connect Tailscale on your phone and PC using the same account. Paste the address and phone token from Pair-JARVIS-Mobile on your PC.");
        SharedPreferences prefs=getSharedPreferences("connection",MODE_PRIVATE);
        address=new EditText(this);address.setHint("http://100.x.x.x:18797");address.setSingleLine();address.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);address.setText(prefs.getString("address",""));layout.addView(address);
        token=new EditText(this);token.setHint("Phone token");token.setSingleLine();token.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);token.setText(prefs.getString("token",""));layout.addView(token);
        button(layout,"Save pairing",v->{try{
            String a=Connection.validateAddress(address.getText().toString());String t=token.getText().toString().trim();
            if(!t.matches("[A-Za-z0-9_-]{40,100}"))throw new Exception("Paste the complete phone token.");
            if(VoiceService.running)throw new Exception("Stop listening before changing pairing.");
            prefs.edit().putString("address",a).putString("token",t).apply();toast("Pairing saved on this phone.");
        }catch(Exception e){toast(e.getMessage());}});
        button(layout,"Test computer connection",v->{new Thread(()->{try{
            org.json.JSONObject result=Connection.request(this,"/health",null,null,null);
            runOnUiThread(()->toast("Bridge: "+result.optString("bridge")+"; computer: "+result.optString("computer")));
        }catch(Exception e){runOnUiThread(()->toast(e.getMessage()));}}).start();});
        status=label(layout,"Stopped");status.setTextColor(Color.rgb(106,220,230));
        button(layout,"Start hands-free listening",v->startVoice());
        button(layout,"Stop listening",v->stopService(new Intent(this,VoiceService.class)));
        label(layout,"Say ‘Jarvis’, wait for ‘Yes?’, then speak a command. Wake listening stays offline. Only the command recording goes to your PC. Replies use the phone’s speech voice. Say ‘stop listening’ while waiting for a wake word to stop. The notification also has a Stop button.");
        label(layout,"Calls take priority: JARVIS releases the microphone when a normal phone call rings. Enable caller announcements in Phone settings and ‘Activate for incoming calls’ in Google Voice Access. Call answering is handled by Android, not this app.");
        button(layout,"Open accessibility settings",v->startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        button(layout,"Open app battery and permissions",v->startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,android.net.Uri.parse("package:"+getPackageName()))));
        label(layout,"For the first test: connect the Raptor earbuds, allow microphone, nearby devices, phone state and notifications, then start listening with this screen open. Lock the phone only after testing. Bluetooth routing and wind performance still need testing on your hardware. Calls and other recording apps can interrupt listening. No boot-time or hidden microphone start.");
    }
    void startVoice(){
        String[] required={Manifest.permission.RECORD_AUDIO,Manifest.permission.BLUETOOTH_CONNECT,Manifest.permission.READ_PHONE_STATE,Manifest.permission.POST_NOTIFICATIONS};
        ArrayList<String> missing=new ArrayList<>();
        for(String p:required)if(checkSelfPermission(p)!=PackageManager.PERMISSION_GRANTED)missing.add(p);
        if(!missing.isEmpty()){requestPermissions(missing.toArray(new String[0]),10);return;}
        try{Connection.validateAddress(getSharedPreferences("connection",MODE_PRIVATE).getString("address",""));
            if(getSharedPreferences("connection",MODE_PRIVATE).getString("token","").length()<40)throw new Exception("Save pairing first.");
            startForegroundService(new Intent(this,VoiceService.class));
        }catch(Exception e){toast(e.getMessage());}
    }
    @Override public void onRequestPermissionsResult(int r,String[] p,int[] g){super.onRequestPermissionsResult(r,p,g);if(r==10){for(int result:g)if(result!=PackageManager.PERMISSION_GRANTED){toast("Allow the requested permissions before starting.");return;}startVoice();}}
    @Override public void onResume(){super.onResume();handler.post(refresh);}
    @Override public void onPause(){handler.removeCallbacks(refresh);super.onPause();}
    TextView label(LinearLayout l,String s){TextView t=new TextView(this);t.setText(s);t.setTextSize(16);t.setPadding(0,16,0,16);l.addView(t);return t;}
    void button(LinearLayout l,String s,View.OnClickListener listener){Button b=new Button(this);b.setText(s);b.setOnClickListener(listener);l.addView(b);}
    void toast(String s){new android.app.AlertDialog.Builder(this).setMessage(s).setPositiveButton("OK",null).show();}
}
