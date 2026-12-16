package com.air.tgdrive;
import android.app.*;
import android.os.*;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.util.concurrent.*;
public class MainActivity extends Activity {
    Api api; LinearLayout page; TextView status; ExecutorService pool=Executors.newSingleThreadExecutor();
    interface Job {String run()throws Exception;}
    @Override public void onCreate(Bundle b){super.onCreate(b);api=new Api(this);ScrollView sc=new ScrollView(this);page=new LinearLayout(this);page.setOrientation(1);page.setPadding(32,44,32,32);sc.addView(page);setContentView(sc);
        TextView title=new TextView(this);title.setText("AirCloudies");title.setTextSize(32);title.setTextColor(0xff124563);page.addView(title);
        TextView desc=new TextView(this);desc.setText("Telegram cloud camera & drive\nNo persistent capture files on this device.");desc.setTextSize(16);page.addView(desc);
        status=new TextView(this);status.setPadding(0,24,0,24);status.setText("Pair once. Your connection is remembered.");page.addView(status);
        button(api.configured()?"Pair another device / server":"Pair with Oracle (once)",this::pair);button("Cloud camera",()->startActivity(new Intent(this,CameraActivity.class)));button("Browse cloud files",()->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE).putExtra(android.provider.DocumentsContract.EXTRA_INITIAL_URI,android.provider.DocumentsContract.buildDocumentUri(CloudProvider.AUTH,"root")),9));button("Import file to Telegram",()->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE),8));button("Refresh status / recent files",this::refresh);button("Manual connection / recovery",this::configure);button("Telegram login recovery",this::login);button("Change storage channel",this::channels);
        if(!api.configured())pair();
    }
    @Override protected void onResume(){super.onResume();if(api!=null&&api.configured())refresh();}
    void pair(){ask("One-time device pairing","Paste the HTTPS pairing link from Oracle",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD,link->job("Pairing securely…",()->{api.pair(link);getContentResolver().notifyChange(android.provider.DocumentsContract.buildRootsUri(CloudProvider.AUTH),null);JSONObject s=api.json("GET","/status",null);return s.optBoolean("authorized")&&s.optString("channel","").length()>0?"Ready · Telegram connected. Open Cloud camera or Browse cloud files.":"Paired · Telegram setup needs recovery on Oracle.";}));}
    void button(String text,Runnable action){Button b=new Button(this);b.setAllCaps(false);b.setText(text);b.setOnClickListener(v->action.run());page.addView(b);}
    void job(String working,Job task){status.setText(working);pool.execute(()->{try{String s=task.run();runOnUiThread(()->status.setText(s));}catch(Exception e){runOnUiThread(()->status.setText("Error: "+e.getMessage()));}});}
    void configure(){LinearLayout l=new LinearLayout(this);l.setOrientation(1);EditText url=new EditText(this),key=new EditText(this);url.setHint("https://drive.example.com");url.setText(api.url());key.setHint("Server access key");key.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);l.addView(url);l.addView(key);new AlertDialog.Builder(this).setTitle("Personal Oracle server").setView(l).setNegativeButton("Cancel",null).setPositiveButton("Connect",(d,w)->job("Connecting…",()->{api.configure(url.getText().toString(),key.getText().toString());getContentResolver().notifyChange(android.provider.DocumentsContract.buildRootsUri(CloudProvider.AUTH),null);return api.json("GET","/status",null).toString(2);})).show();}
    interface Value{void accept(String v);}
    void ask(String title,String hint,int type,Value action){EditText e=new EditText(this);e.setHint(hint);e.setInputType(type);new AlertDialog.Builder(this).setTitle(title).setView(e).setNegativeButton("Cancel",null).setPositiveButton("Continue",(d,w)->action.accept(e.getText().toString())).show();}
    void login(){ask("Telegram sign in","+91…",InputType.TYPE_CLASS_PHONE,phone->job("Requesting Telegram code…",()->{api.json("POST","/auth/phone",Api.obj("phone",phone));runOnUiThread(this::code);return "Code requested. Check Telegram.";}));}
    void code(){ask("Enter Telegram verification code","Code",InputType.TYPE_CLASS_NUMBER,code->job("Verifying…",()->{JSONObject r=api.json("POST","/auth/code",Api.obj("code",code));if("password".equals(r.getString("state"))){runOnUiThread(this::password);return "Two-step password required.";}return "Telegram connected. Select a private channel.";}));}
    void password(){ask("Telegram two-step verification","Password",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD,p->job("Verifying…",()->{api.json("POST","/auth/password",Api.obj("password",p));return "Telegram connected. Select a private channel.";}));}
    void channels(){job("Loading channels…",()->{JSONArray a=api.json("GET","/channels",null).getJSONArray("channels");if(a.length()==0)return "Create a private channel in Telegram first.";String[] names=new String[a.length()];for(int i=0;i<a.length();i++)names[i]=a.getJSONObject(i).getString("name");runOnUiThread(()->new AlertDialog.Builder(this).setTitle("Storage destination").setItems(names,(d,w)->job("Selecting…",()->{api.json("POST","/channel",Api.obj("channel",a.getJSONObject(w).getString("id")));return "Selected: "+names[w];})).show());return "Choose a private channel.";});}
    void refresh(){job("Checking server…",()->{JSONObject s=api.json("GET","/status",null);StringBuilder out=new StringBuilder("Telegram: "+(s.optBoolean("authorized")?"connected":"sign-in required")+"\nChannel: "+s.optString("channel","not selected"));JSONArray a=api.json("GET","/files",null).getJSONArray("files");for(int i=0;i<Math.min(15,a.length());i++){JSONObject j=a.getJSONObject(i);out.append("\n").append(j.getString("name")).append(" · ").append(j.getString("status")).append(" ").append(j.optString("error"));}return out.toString();});}
    @Override protected void onActivityResult(int req,int result,Intent data){super.onActivityResult(req,result,data);if(result!=RESULT_OK||data==null||data.getData()==null)return;Uri uri=data.getData();if(req==9){try{startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri,getContentResolver().getType(uri)).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));}catch(ActivityNotFoundException e){status.setText("No compatible viewer installed.");}return;}if(req!=8)return;job("Uploading selected file…",()->{String name="import-"+System.currentTimeMillis();try(Cursor c=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){if(c!=null&&c.moveToFirst())name=c.getString(0);}String mime=getContentResolver().getType(uri);if(mime==null)mime="application/octet-stream";JSONObject j=api.create(name,mime,"root");try(InputStream in=getContentResolver().openInputStream(uri)){if(in==null)throw new IOException("Cannot open source");api.upload(j.getString("id"),in,false);}return "Saved to Telegram: "+name;});}
}
