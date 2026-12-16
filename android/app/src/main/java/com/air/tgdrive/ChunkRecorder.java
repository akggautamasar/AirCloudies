package com.air.tgdrive;
import java.io.*;
import java.util.Arrays;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.json.JSONObject;

/** Bounded in-memory queue; acknowledged chunks survive on Oracle. */
final class ChunkRecorder {
    static final int CHUNK=512*1024, CAPACITY=32;
    static final byte[] END=new byte[0];
    interface Listener {void progress(String s);void stopForBuffer();void finished(String s);void failed(String s);}
    final Api api; final String id; final int rotation; final InputStream in; final AtomicBoolean finalized; final Listener listener;
    final ArrayBlockingQueue<byte[]> queue=new ArrayBlockingQueue<>(CAPACITY);
    final AtomicBoolean failed=new AtomicBoolean(false),stopRequested=new AtomicBoolean(false);
    ChunkRecorder(Api a,String id,int rotation,InputStream in,AtomicBoolean finalized,Listener l){this.api=a;this.id=id;this.rotation=rotation;this.in=in;this.finalized=finalized;this.listener=l;}
    void start(){new Thread(this::read,"cloud-record-reader").start();new Thread(this::send,"cloud-record-sender").start();}
    void enqueue(byte[] b)throws Exception {
        while(!failed.get()){
            if(queue.offer(b,500,TimeUnit.MILLISECONDS))return;
            if(stopRequested.compareAndSet(false,true))listener.stopForBuffer();
        }
        throw new IOException("Upload stopped");
    }
    void read(){try(InputStream source=in){byte[] b=new byte[CHUNK];int n=0;while(!failed.get()){int got=source.read(b,n,b.length-n);if(got<0)break;n+=got;if(n==b.length){enqueue(b);b=new byte[CHUNK];n=0;}}if(n>0)enqueue(Arrays.copyOf(b,n));enqueue(END);}catch(Exception e){fail("Recording stream interrupted: "+e.getMessage());}}
    interface Operation {void run()throws Exception;}
    void retry(Operation op)throws Exception {for(int attempt=0;;attempt++){try{op.run();return;}catch(Exception e){String m=e.getMessage()==null?"":e.getMessage();if(attempt>=7||m.matches("(?s)HTTP (400|401|403|404|409|413|422|507):.*"))throw e;listener.progress("Network retry · buffered "+queue.size()+"/"+CAPACITY+" chunks");Thread.sleep(Math.min(15000,1000L<<Math.min(attempt,4)));}}}
    void send(){int seq=0;try{while(!failed.get()){byte[] b=queue.poll(1,TimeUnit.SECONDS);if(b==null)continue;if(b==END){if(!finalized.get())throw new IOException("Recorder did not finalize; received chunks retained on Oracle");if(seq==0)throw new IOException("No video captured");final int count=seq;retry(()->api.finishRecording(id,count,rotation));listener.finished("Recording safely queued on Oracle · Telegram processing continues");return;}final int index=seq;retry(()->api.sendChunk(id,index,b));seq++;listener.progress("Cloud recording · "+(seq/2.0)+" MiB chunks sent · buffer "+queue.size()+"/"+CAPACITY);}}catch(Exception e){fail("Transfer interrupted; acknowledged chunks retained on Oracle. "+e.getMessage());}}
    void fail(String s){if(failed.compareAndSet(false,true)){queue.clear();try{in.close();}catch(IOException ignored){}listener.failed(s);}}
}
