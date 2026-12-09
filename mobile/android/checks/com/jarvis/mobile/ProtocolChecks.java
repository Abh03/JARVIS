package com.jarvis.mobile;
public class ProtocolChecks {
    public static void main(String[] args) throws Exception {
        for(String good:new String[]{"http://100.64.0.1:18797","http://100.127.255.254:18797/"})
            if(!Connection.validateAddress(good).startsWith("http://100."))throw new AssertionError();
        for(String bad:new String[]{"http://192.168.1.1:18797","http://127.0.0.1:18797","https://100.64.0.1:18797",
                "http://100.128.0.1:18797","http://100.64.0.1:80","http://example.com:18797","http://user@100.64.0.1:18797",
                "http://100.64.0.1:18797/command","http://100.64.0.1:18797/?x=1","http://100.64.0.1:18797/#token",
                "http://100.064.0.1:18797","http://100.64.0.256:18797"}){
            boolean rejected=false;try{Connection.validateAddress(bad);}catch(Exception e){rejected=true;}
            if(!rejected)throw new AssertionError("Accepted unsafe endpoint: "+bad);
        }
        System.out.println("Android endpoint validation checks passed (2 valid, 12 rejected).");
    }
}
