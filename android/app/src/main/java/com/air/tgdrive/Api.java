package com.air.tgdrive;
import android.content.Context;
import android.content.SharedPreferences;
import android.util.Base64;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
final class Api {
    final Context ctx; final SharedPreferences prefs; private String savedUrl,savedKey,savedIv;
    Api(Context c){ctx=c.getApplicationContext(); prefs=ctx.getSharedPreferences("connection",0); reload();}
    void reload(){savedUrl=prefs.getString("url","");savedKey=prefs.getString("key","");savedIv=prefs.getString("iv","");}
    boolean configured(){return !savedUrl.isEmpty()&&!savedKey.isEmpty();}
    String url(){return savedUrl;}
    String rootId(){try{byte[] d=java.security.MessageDigest.getInstance("SHA-256").digest((savedUrl+"\n"+key()).getBytes(StandardCharsets.UTF_8));return "root-"+Base64.encodeToString(d,Base64.URL_SAFE|Base64.NO_WRAP|Base64.NO_PADDING);}catch(Exception e){return "disconnected";}}
    void clear(){prefs.edit().clear().commit();reload();}
    javax.crypto.SecretKey secret() throws Exception {
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore"); ks.load(null);
        if(!ks.containsAlias("air-access")) {
            KeyGenerator kg=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
            kg.init(new KeyGenParameterSpec.Builder("air-access",KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build()); kg.generateKey();
        }
        return (javax.crypto.SecretKey)ks.getKey("air-access",null);
    }
    void configure(String url,String key)throws Exception {
        URI u=new URI(url.trim()); if(!"https".equals(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||u.getQuery()!=null||u.getFragment()!=null)throw new IOException("Use an HTTPS server URL");
        if(key.length()<32) throw new IOException("Access key must be at least 32 characters");
        Cipher c=Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.ENCRYPT_MODE,secret());
        prefs.edit().putString("url",url.trim().replaceAll("/+$", "")).putString("key",Base64.encodeToString(c.doFinal(key.getBytes(StandardCharsets.UTF_8)),Base64.NO_WRAP)).putString("iv",Base64.encodeToString(c.getIV(),Base64.NO_WRAP)).commit();reload();
    }
    void pair(String link)throws Exception {
        URI u=new URI(link.trim());
        if(!"https".equals(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||u.getQuery()!=null||u.getFragment()==null||!u.getFragment().matches("[a-f0-9]{64}"))throw new IOException("Paste the complete HTTPS pairing link from Oracle");
        String base=new URI(u.getScheme(),null,u.getHost(),u.getPort(),u.getPath(),null,null).toString().replaceAll("/+$","");
        HttpURLConnection c=(HttpURLConnection)new URL(base+"/pair").openConnection();
        try{c.setInstanceFollowRedirects(false);c.setConnectTimeout(20000);c.setReadTimeout(30000);c.setRequestMethod("POST");c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");try(OutputStream out=c.getOutputStream()){out.write(obj("code",u.getFragment()).toString().getBytes(StandardCharsets.UTF_8));}ensure(c);JSONObject response=new JSONObject(read(c.getInputStream()));configure(base,response.getString("key"));}finally{c.disconnect();}
    }
    String key()throws Exception { Cipher c=Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.DECRYPT_MODE,secret(),new GCMParameterSpec(128,Base64.decode(savedIv,Base64.NO_WRAP))); return new String(c.doFinal(Base64.decode(savedKey,Base64.NO_WRAP)),StandardCharsets.UTF_8); }
    HttpURLConnection connect(String method,String path)throws Exception {
        if(!configured())throw new IOException("Configure server in AirCloudies first");
        HttpURLConnection c=(HttpURLConnection)new URL(url()+path).openConnection(); c.setInstanceFollowRedirects(false); c.setRequestMethod(method); c.setConnectTimeout(20000); c.setReadTimeout(30000); c.setRequestProperty("Authorization","Bearer "+key()); return c;
    }
    static JSONObject loginRequest(String base,String method,String path,String token,JSONObject body)throws Exception {
        URI u=new URI(base);if(!"https".equals(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||u.getQuery()!=null||u.getFragment()!=null)throw new IOException("HTTPS server required");
        HttpURLConnection c=(HttpURLConnection)new URL(base+path).openConnection();try{c.setInstanceFollowRedirects(false);c.setConnectTimeout(20000);c.setReadTimeout(30000);c.setRequestMethod(method);if(token!=null)c.setRequestProperty("Authorization","Bearer "+token);if(body!=null){c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");try(OutputStream out=c.getOutputStream()){out.write(body.toString().getBytes(StandardCharsets.UTF_8));}}ensure(c);return new JSONObject(read(c.getInputStream()));}finally{c.disconnect();}
    }
    static JSONObject obj(String... pairs)throws JSONException {JSONObject j=new JSONObject(); for(int i=0;i<pairs.length;i+=2)j.put(pairs[i],pairs[i+1]); return j;}
    static void copy(InputStream in,OutputStream out)throws IOException {byte[] b=new byte[65536]; int n; while((n=in.read(b))!=-1)out.write(b,0,n);}
    static String read(InputStream in)throws IOException {if(in==null)return ""; try(InputStream i=in;ByteArrayOutputStream b=new ByteArrayOutputStream()){copy(i,b);return b.toString("UTF-8");}}
    static void ensure(HttpURLConnection c)throws IOException {int n=c.getResponseCode(); if(n<200||n>=300)throw new IOException("HTTP "+n+": "+read(c.getErrorStream()));}
    JSONObject json(String method,String path,JSONObject body)throws Exception {HttpURLConnection c=connect(method,path); try {if(body!=null){c.setDoOutput(true); c.setRequestProperty("Content-Type","application/json"); try(OutputStream o=c.getOutputStream()){o.write(body.toString().getBytes(StandardCharsets.UTF_8));}} ensure(c);return new JSONObject(read(c.getInputStream()));}finally{c.disconnect();}}
    JSONObject create(String name,String mime,String parent)throws Exception{return json("POST","/files",obj("name",name,"mime",mime,"parent",parent));}
    JSONObject createCapture(String name,String mime,String captured)throws Exception {return json("POST","/files",obj("name",name,"mime",mime,"parent","root","captured_at",captured));}
    JSONObject upload(String id,InputStream in,boolean video)throws Exception {return upload(id,in,video,()->true);}
    JSONObject upload(String id,InputStream in,boolean video,java.util.function.BooleanSupplier complete)throws Exception {return upload(id,in,video,complete,0);}
    JSONObject upload(String id,InputStream in,boolean video,java.util.function.BooleanSupplier complete,int rotation)throws Exception {HttpURLConnection c=connect("PUT","/files/"+id+"/content?transport="+(video?"mpegts":"raw")+"&rotation="+rotation);try{c.setReadTimeout(45*60*1000);c.setDoOutput(true);c.setChunkedStreamingMode(65536);c.setRequestProperty("Content-Type","application/octet-stream");try(OutputStream out=c.getOutputStream()){copy(in,out);if(complete.getAsBoolean())out.write("AIR-TGDRIVE-END-1".getBytes(StandardCharsets.US_ASCII));}ensure(c);return new JSONObject(read(c.getInputStream()));}finally{c.disconnect();}}
    void sendChunk(String id,int seq,byte[] bytes)throws Exception {
        HttpURLConnection c=connect("PUT","/recordings/"+id+"/chunks/"+seq);
        try{c.setDoOutput(true);c.setFixedLengthStreamingMode(bytes.length);c.setReadTimeout(30000);c.setRequestProperty("Content-Type","application/octet-stream");
            byte[] digest=java.security.MessageDigest.getInstance("SHA-256").digest(bytes);StringBuilder hash=new StringBuilder();for(byte b:digest)hash.append(String.format(java.util.Locale.US,"%02x",b&255));c.setRequestProperty("X-Chunk-SHA256",hash.toString());
            try(OutputStream out=c.getOutputStream()){out.write(bytes);}ensure(c);read(c.getInputStream());
        }finally{c.disconnect();}
    }
    JSONObject finishRecording(String id,int count,int rotation)throws Exception {JSONObject b=new JSONObject();b.put("count",count);b.put("rotation",rotation);return json("POST","/recordings/"+id+"/finish",b);}
    void download(String id,OutputStream out)throws Exception {HttpURLConnection c=connect("GET","/files/"+id+"/content");try{ensure(c);try(InputStream in=c.getInputStream()){copy(in,out);}}finally{c.disconnect();}}
}
