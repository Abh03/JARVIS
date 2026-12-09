package com.jarvis.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import java.net.HttpURLConnection;
import java.net.URL;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;

public final class Connection {
    // Cleartext is permitted only inside the encrypted Tailscale tunnel.
    public static String validateAddress(String input) throws Exception {
        URL u = new URL(input.trim());
        String[] parts = u.getHost().split("\\.");
        if (!u.getProtocol().equals("http") || parts.length != 4 || u.getPort() != 18797 ||
            u.getUserInfo() != null || u.getQuery() != null || u.getRef() != null ||
            !(u.getPath().isEmpty() || u.getPath().equals("/"))) throw new Exception("Use http://100.x.x.x:18797 from PC pairing.");
        int[] ip = new int[4];
        for (int i=0;i<4;i++) {
            if (!parts[i].matches("[0-9]{1,3}")) throw new Exception("Invalid address");
            ip[i]=Integer.parseInt(parts[i]);
            if (ip[i]>255 || !parts[i].equals(Integer.toString(ip[i]))) throw new Exception("Invalid address");
        }
        if (ip[0]!=100 || ip[1]<64 || ip[1]>127) throw new Exception("A Tailscale address is required.");
        return "http://"+u.getHost()+":18797";
    }
    public static JSONObject request(Context context, String path, byte[] body, String contentType, String id) throws Exception {
        SharedPreferences prefs=context.getSharedPreferences("connection",Context.MODE_PRIVATE);
        String address=validateAddress(prefs.getString("address",""));
        String token=prefs.getString("token","");
        if (!token.matches("[A-Za-z0-9_-]{40,100}")) throw new Exception("Pair this phone first.");
        HttpURLConnection conn=(HttpURLConnection)new URL(address+path).openConnection(java.net.Proxy.NO_PROXY);
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(10000); conn.setReadTimeout(610000);
        conn.setRequestProperty("Authorization","Bearer "+token);
        if(id!=null) conn.setRequestProperty("X-Request-ID",id);
        try {
            if(body!=null) {
                conn.setRequestMethod("POST"); conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type",contentType);
                conn.setFixedLengthStreamingMode(body.length);
                try(java.io.OutputStream out=conn.getOutputStream()){out.write(body);}
            }
            int code=conn.getResponseCode();
            if(code!=200) throw new Exception("Connection returned "+code+". No command was retried.");
            try(InputStream in=conn.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buffer=new byte[4096]; int n;
                while((n=in.read(buffer))!=-1){out.write(buffer,0,n);if(out.size()>65536)throw new Exception("Reply too large");}
                return new JSONObject(out.toString("UTF-8"));
            }
        } finally {conn.disconnect();}
    }
}
