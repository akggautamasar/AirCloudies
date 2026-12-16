package com.air.tgdrive;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.os.*;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.provider.DocumentsContract.Root;
import android.provider.DocumentsProvider;
import org.json.*;
import java.io.*;
import java.net.URLEncoder;
import java.util.concurrent.*;
public class CloudProvider extends DocumentsProvider {
    static final String AUTH="com.air.tgdrive.documents";
    private static final String[] ROOT={Root.COLUMN_ROOT_ID,Root.COLUMN_DOCUMENT_ID,Root.COLUMN_TITLE,Root.COLUMN_SUMMARY,Root.COLUMN_FLAGS,Root.COLUMN_ICON};
    private static final String[] DOC={Document.COLUMN_DOCUMENT_ID,Document.COLUMN_DISPLAY_NAME,Document.COLUMN_MIME_TYPE,Document.COLUMN_FLAGS,Document.COLUMN_SIZE,Document.COLUMN_LAST_MODIFIED,Document.COLUMN_SUMMARY};
    final ExecutorService pool=Executors.newCachedThreadPool(); 
    @Override public boolean onCreate(){return true;}
    static FileNotFoundException err(Exception e){FileNotFoundException x=new FileNotFoundException(e.getMessage());x.initCause(e);return x;}
    @Override public Cursor queryRoots(String[] projection){Api api=new Api(getContext());MatrixCursor c=new MatrixCursor(projection==null?ROOT:projection);if(api.configured()){MatrixCursor.RowBuilder r=c.newRow();r.add(Root.COLUMN_ROOT_ID,"root");r.add(Root.COLUMN_DOCUMENT_ID,"root");r.add(Root.COLUMN_TITLE,"AirCloudies");r.add(Root.COLUMN_SUMMARY,"Telegram cloud");r.add(Root.COLUMN_FLAGS,Root.FLAG_SUPPORTS_CREATE);r.add(Root.COLUMN_ICON,android.R.drawable.ic_menu_save);}return c;}
    void row(MatrixCursor c,JSONObject j)throws JSONException {String id=j.getString("id"),state=j.getString("status"); int flags=0;if("folder".equals(state)){flags|=Document.FLAG_DIR_SUPPORTS_CREATE;}else if("pending".equals(state)||"failed".equals(state)){flags|=Document.FLAG_SUPPORTS_WRITE;}if(!"root".equals(id)&&!"uploading".equals(state))flags|=Document.FLAG_SUPPORTS_DELETE|Document.FLAG_SUPPORTS_RENAME;MatrixCursor.RowBuilder r=c.newRow();r.add(Document.COLUMN_DOCUMENT_ID,id);r.add(Document.COLUMN_DISPLAY_NAME,j.getString("name"));r.add(Document.COLUMN_MIME_TYPE,j.getString("mime"));r.add(Document.COLUMN_FLAGS,flags);r.add(Document.COLUMN_SIZE,"ready".equals(state)?j.optLong("size"):null);r.add(Document.COLUMN_LAST_MODIFIED,j.optLong("updated"));r.add(Document.COLUMN_SUMMARY,"ready".equals(state)||"folder".equals(state)?null:state+" "+j.optString("error"));}
    @Override public Cursor queryDocument(String id,String[] projection)throws FileNotFoundException {Api api=new Api(getContext());MatrixCursor c=new MatrixCursor(projection==null?DOC:projection);try{row(c,"root".equals(id)?Api.obj("id","root","name","AirCloudies","mime",Document.MIME_TYPE_DIR,"status","folder"):api.json("GET","/files/"+id,null));return c;}catch(Exception e){throw err(e);}}
    @Override public Cursor queryChildDocuments(String parent,String[] projection,String sort)throws FileNotFoundException {Api api=new Api(getContext());MatrixCursor c=new MatrixCursor(projection==null?DOC:projection);try{JSONArray a=api.json("GET","/files?parent="+URLEncoder.encode(parent,"UTF-8"),null).getJSONArray("files");for(int i=0;i<a.length();i++)row(c,a.getJSONObject(i));c.setNotificationUri(getContext().getContentResolver(),DocumentsContract.buildChildDocumentsUri(AUTH,parent));return c;}catch(Exception e){throw err(e);}}
    void notifyParent(String parent){getContext().getContentResolver().notifyChange(DocumentsContract.buildChildDocumentsUri(AUTH,parent),null);}
    @Override public String createDocument(String parent,String mime,String name)throws FileNotFoundException {Api api=new Api(getContext());try{String id=api.create(name,mime,parent).getString("id");notifyParent(parent);return id;}catch(Exception e){throw err(e);}}
    @Override public String renameDocument(String id,String name)throws FileNotFoundException {Api api=new Api(getContext());try{JSONObject j=api.json("POST","/files/"+id+"/rename",Api.obj("name",name));notifyParent(j.getString("parent"));return id;}catch(Exception e){throw err(e);}}
    @Override public void deleteDocument(String id)throws FileNotFoundException {Api api=new Api(getContext());try{String parent=api.json("GET","/files/"+id,null).getString("parent");api.json("DELETE","/files/"+id,null);notifyParent(parent);}catch(Exception e){throw err(e);}}
    @Override public boolean isChildDocument(String parent,String child){Api api=new Api(getContext());try{String id=child;for(int i=0;i<100&&!"root".equals(id);i++){id=api.json("GET","/files/"+id,null).getString("parent");if(parent.equals(id))return true;}return false;}catch(Exception e){return false;}}
    @Override public ParcelFileDescriptor openDocument(String id,String mode,CancellationSignal signal)throws FileNotFoundException {
        Api api=new Api(getContext());try{JSONObject j=api.json("GET","/files/"+id,null);String state=j.getString("status"),parent=j.getString("parent");
            if("r".equals(mode)&&!"ready".equals(state))throw new IOException("File not ready");
            if(!"r".equals(mode)&&!( ("w".equals(mode)||"wt".equals(mode)) && ("pending".equals(state)||"failed".equals(state))))throw new IOException("Only sequential reads and new-file writes supported");
            ParcelFileDescriptor[] pipe=ParcelFileDescriptor.createReliablePipe();
            boolean reading="r".equals(mode);ParcelFileDescriptor worker=pipe[reading?1:0], caller=pipe[reading?0:1];
            pool.execute(()->{try{if(reading){OutputStream out=new FileOutputStream(worker.getFileDescriptor());api.download(id,out);out.flush();}else{InputStream in=new FileInputStream(worker.getFileDescriptor());api.upload(id,in,false,()->{try{worker.checkError();return true;}catch(IOException e){return false;}});}worker.close();}catch(Exception e){try{worker.closeWithError("Cloud transfer failed: "+e.getMessage());}catch(IOException ignored){}}finally{notifyParent(parent);}});
            return caller;
        }catch(Exception e){throw err(e);}
    }
}
