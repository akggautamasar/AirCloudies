package com.air.tgdrive;

import android.app.*;
import android.graphics.*;
import android.os.*;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.util.concurrent.*;
import com.google.zxing.*;
import com.google.zxing.common.BitMatrix;

/** Explicit user-authorized Telegram connection. No Telegram session strings leave Oracle. */
public class LoginActivity extends Activity {
    static final String DEFAULT_SERVER="https://161.118.182.6.sslip.io";
    Api api; final ExecutorService net=Executors.newSingleThreadExecutor(); final Handler ui=new Handler(Looper.getMainLooper());
    LinearLayout page; TextView status; ImageView qr; EditText server; Button qrButton,phoneButton,keyButton,sessionButton; volatile String token,base; volatile boolean committed,closed; volatile int epoch; volatile boolean working;
    int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    @Override public void onCreate(Bundle b){super.onCreate(b);api=new Api(this);getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);ScrollView sc=new ScrollView(this);page=new LinearLayout(this);page.setOrientation(1);page.setPadding(dp(24),dp(32),dp(24),dp(24));sc.addView(page);setContentView(sc);
        TextView title=new TextView(this);title.setText("Connect Telegram");title.setTextSize(28);title.setGravity(Gravity.CENTER);page.addView(title);
        TextView desc=new TextView(this);desc.setText("Connect your own Telegram account to AirCloudies. Your authorized Telegram session is held on the selected Oracle server, which can access your account through Telegram's API. Only connect to a server you trust. You can revoke its session from Telegram Settings → Devices.");desc.setPadding(0,dp(14),0,dp(16));page.addView(desc);
        server=new EditText(this);server.setSingleLine(true);server.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);server.setText(api.configured()?api.url():DEFAULT_SERVER);page.addView(server);
        qrButton=button("QR Scan",()->begin(true));phoneButton=button("Phone + 2FA",()->begin(false));sessionButton=button("Paste Telegram Session String",this::importSession);keyButton=button("Paste AirCloudies device key",this::pasteKey);
        qr=new ImageView(this);qr.setAdjustViewBounds(true);qr.setVisibility(View.GONE);page.addView(qr,new LinearLayout.LayoutParams(-1,dp(260)));
        status=new TextView(this);status.setPadding(0,dp(12),0,dp(12));status.setText("QR login requires Telegram on another device to scan this screen.");page.addView(status);
        button("Cancel / back",this::finish);
    }
    Button button(String name,Runnable r){Button b=new Button(this);b.setAllCaps(false);b.setText(name);b.setOnClickListener(v->r.run());page.addView(b);return b;}
    void message(String s){ui.post(()->{if(!closed)status.setText(s);});}
    void busy(boolean yes){working=yes;ui.post(()->{if(closed)return;qrButton.setEnabled(!yes);phoneButton.setEnabled(!yes);keyButton.setEnabled(!yes);sessionButton.setEnabled(!yes);server.setEnabled(!yes);});}
    interface Job{void run()throws Exception;}
    void run(Job r){net.execute(()->{try{r.run();}catch(Exception e){message("Connection failed: "+e.getMessage());busy(false);}});}
    String serverUrl(){return server.getText().toString().trim().replaceAll("/+$","");}
    JSONObject req(String method,String path,JSONObject b)throws Exception{return Api.loginRequest(base,method,path,token,b);}
    void cancelPrevious(){String old=token,host=base;token=null;if(old!=null&&!committed)try{Api.loginRequest(host,"POST","/auth/cancel",old,new JSONObject());}catch(Exception ignored){}}
    void begin(boolean scan){if(working)return;if(api.configured()){new AlertDialog.Builder(this).setTitle("Connect a different account?").setMessage("Your current connection is replaced only after the new account signs in. Existing cloud files remain on the server.").setNegativeButton("Cancel",null).setPositiveButton("Continue",(d,w)->beginConfirmed(scan)).show();}else beginConfirmed(scan);}
    void beginConfirmed(boolean scan){if(working)return;String host=serverUrl();int attempt=++epoch;busy(true);qr.setVisibility(View.GONE);message("Creating a private login attempt…");run(()->{cancelPrevious();base=host;JSONObject r=Api.loginRequest(host,"POST","/accounts/start",null,new JSONObject());token=r.getString("key");if(closed||attempt!=epoch){cancelPrevious();return;}if(scan)startQr(attempt);else ui.post(()->phone(attempt));});}
    void startQr(int attempt)throws Exception{JSONObject r=req("POST","/auth/qr",new JSONObject());BitMatrix m=new MultiFormatWriter().encode(r.getString("url"),BarcodeFormat.QR_CODE,600,600);Bitmap bitmap=Bitmap.createBitmap(m.getWidth(),m.getHeight(),Bitmap.Config.ARGB_8888);int[] pix=new int[m.getWidth()*m.getHeight()];for(int y=0;y<m.getHeight();y++)for(int x=0;x<m.getWidth();x++)pix[y*m.getWidth()+x]=m.get(x,y)?Color.BLACK:Color.WHITE;bitmap.setPixels(pix,0,m.getWidth(),0,0,m.getWidth(),m.getHeight());ui.post(()->{if(closed||attempt!=epoch)return;qr.setImageBitmap(bitmap);qr.setVisibility(View.VISIBLE);status.setText("On your other device: Telegram → Settings → Devices → Link Desktop Device. Scan this QR and approve AirCloudies.");poll(attempt);});}
    void poll(int attempt){ui.postDelayed(()->{if(closed||attempt!=epoch)return;run(()->{String state=req("GET","/auth/qr/status",null).getString("state");if("ready".equals(state))complete(attempt);else if("password".equals(state))ui.post(()->{qr.setVisibility(View.GONE);password(attempt);});else if("waiting".equals(state))poll(attempt);else{message("QR expired or failed. Tap QR Scan to generate a new login.");ui.post(()->qr.setVisibility(View.GONE));busy(false);}});},1500);}
    interface Answer{void accept(String value);}
    void ask(String title,String hint,int type,Answer a){if(closed)return;EditText e=new EditText(this);e.setHint(hint);e.setInputType(type);new AlertDialog.Builder(this).setTitle(title).setView(e).setNegativeButton("Cancel",(d,w)->abandon()).setPositiveButton("Continue",(d,w)->a.accept(e.getText().toString().trim())).setOnCancelListener(d->abandon()).show();}
    void abandon(){epoch++;qr.setVisibility(View.GONE);busy(false);run(this::cancelPrevious);message("Login cancelled");}
    void phone(int attempt){ask("Your Telegram phone number","+91…",InputType.TYPE_CLASS_PHONE,v->run(()->{req("POST","/auth/phone",Api.obj("phone",v));ui.post(()->code(attempt));}));}
    void code(int attempt){ask("Telegram verification code","Enter code received in Telegram",InputType.TYPE_CLASS_NUMBER,v->run(()->{String state=req("POST","/auth/code",Api.obj("code",v)).getString("state");if("password".equals(state))ui.post(()->password(attempt));else complete(attempt);}));}
    void password(int attempt){ask("Telegram two-step verification","Your Telegram password",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD,v->run(()->{req("POST","/auth/password",Api.obj("password",v));complete(attempt);}));}
    void complete(int attempt)throws Exception{if(closed||attempt!=epoch)return;JSONObject s=req("GET","/status",null);if(!s.optBoolean("authorized"))throw new java.io.IOException("Telegram authorization incomplete");api.configure(base,token);committed=true;getContentResolver().notifyChange(android.provider.DocumentsContract.buildRootsUri(CloudProvider.AUTH),null);ui.post(()->{if(closed)return;qr.setVisibility(View.GONE);busy(false);status.setText("Telegram connected. Your account is separate from other AirCloudies users.");if(s.isNull("channel")||s.optString("channel","").isEmpty()){new AlertDialog.Builder(this).setTitle("Set up private storage").setMessage("Create a new private Telegram channel named AirCloudies Private Drive for your own media? You can also select an existing private channel from the main screen.").setNegativeButton("Choose later",(d,w)->finish()).setPositiveButton("Create private drive",(d,w)->{busy(true);run(()->{req("POST","/channel/create",new JSONObject());ui.post(this::finish);});}).show();}else finish();});}
    void importSession(){if(working)return;String host=serverUrl();new AlertDialog.Builder(this).setTitle("Import your Telegram session").setMessage("Use only a Telethon StringSession created for your own account. It grants access to your Telegram account, so only import it on a trusted server. Do not reuse a session that is active in another client. Your existing AirCloudies connection is replaced only after success.").setNegativeButton("Cancel",null).setPositiveButton("I understand · continue",(d,w)->{
        EditText e=new EditText(this);e.setHint("Telethon StringSession");e.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);e.setSaveEnabled(false);if(Build.VERSION.SDK_INT>=26)e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        new AlertDialog.Builder(this).setTitle("Paste Telegram Session String").setView(e).setNegativeButton("Cancel",(x,y)->e.setText("")).setPositiveButton("Connect",(x,y)->{String value=e.getText().toString().trim();e.setText("");if(value.isEmpty()){message("Session string is required");return;}busy(true);int attempt=++epoch;run(()->{cancelPrevious();base=host;JSONObject r=Api.loginRequest(host,"POST","/accounts/start",null,new JSONObject());token=r.getString("key");if(closed||attempt!=epoch){cancelPrevious();return;}JSONObject body=new JSONObject();body.put("session",value);body.put("consent",true);req("POST","/auth/session",body);complete(attempt);});}).show();
    }).show();}
    void pasteKey(){if(working)return;String host=serverUrl();ask("AirCloudies device key","Not a Telegram session string",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD,k->{busy(true);int attempt=++epoch;run(()->{cancelPrevious();base=host;JSONObject s=Api.loginRequest(host,"GET","/status",k,null);if(!s.optBoolean("authorized"))throw new java.io.IOException("Device key is invalid or login incomplete");if(closed||attempt!=epoch)return;api.configure(host,k);committed=true;ui.post(this::finish);});});}
    @Override protected void onDestroy(){closed=true;epoch++;ui.removeCallbacksAndMessages(null);if(!committed)net.execute(this::cancelPrevious);net.shutdown();super.onDestroy();}
}
