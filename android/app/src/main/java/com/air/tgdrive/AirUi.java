package com.air.tgdrive;
import android.app.Activity;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.view.*;
import android.widget.*;

final class AirUi {
    static final int BG=0xfff5f6fc,WHITE=0xffffffff,INK=0xff171b36,MUTED=0xff65708b,BRAND=0xff5149e8,TEAL=0xff087d72,PALE=0xffeceaff,LINE=0xffe5e7f3;
    static int dp(Context c,float x){return Math.round(x*c.getResources().getDisplayMetrics().density);}
    static GradientDrawable shape(Context c,int color,int rad){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(c,rad));return d;}
    static GradientDrawable gradient(Context c,int a,int b,int rad){GradientDrawable d=new GradientDrawable(GradientDrawable.Orientation.TL_BR,new int[]{a,b});d.setCornerRadius(dp(c,rad));return d;}
    static LinearLayout column(Context c){LinearLayout v=new LinearLayout(c);v.setOrientation(LinearLayout.VERTICAL);return v;}
    static LinearLayout row(Context c){LinearLayout v=new LinearLayout(c);v.setGravity(Gravity.CENTER_VERTICAL);return v;}
    static void pad(View v,int a,int b,int c,int d){Context x=v.getContext();v.setPadding(dp(x,a),dp(x,b),dp(x,c),dp(x,d));}
    static TextView text(Context c,String s,int size,int color,boolean strong){TextView t=new TextView(c);t.setText(s);t.setTextSize(size);t.setTextColor(color);if(strong)t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));return t;}
    static void gap(LinearLayout parent,int n){View v=new View(parent.getContext());parent.addView(v,new LinearLayout.LayoutParams(1,dp(parent.getContext(),n)));}
    static void space(LinearLayout row){row.addView(new View(row.getContext()),new LinearLayout.LayoutParams(0,1,1));}
    static void ripple(View v,int color,int r){Context c=v.getContext();v.setBackground(new RippleDrawable(ColorStateList.valueOf(0x225149e8),shape(c,color,r),shape(c,WHITE,r)));}
    static Button button(Context c,String label,int color,int ink,Runnable action){Button b=new Button(c);b.setAllCaps(false);b.setText(label);b.setTextColor(ink);b.setTextSize(15);b.setTypeface(Typeface.create("sans-serif-medium",0));b.setMinHeight(dp(c,48));b.setMinimumHeight(dp(c,48));pad(b,14,8,14,8);ripple(b,color,15);b.setOnClickListener(v->action.run());return b;}
    static void addButton(LinearLayout l,Button b){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(l.getContext(),8);l.addView(b,p);}
    static LinearLayout card(Context c){LinearLayout l=column(c);l.setBackground(shape(c,WHITE,20));pad(l,16,16,16,16);return l;}
    static ImageView logo(Context c,int size){ImageView v=new ImageView(c);v.setImageResource(R.drawable.air_logo);v.setContentDescription("AirCloudies");v.setLayoutParams(new LinearLayout.LayoutParams(dp(c,size),dp(c,size)));return v;}
    static void bars(Activity a,View root){a.getWindow().setStatusBarColor(BG);a.getWindow().setNavigationBarColor(BG);a.getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        root.setOnApplyWindowInsetsListener((v,i)->{v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i;});}
    static class Glyph extends View {
        final String name;final int color;Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
        Glyph(Context c,String n,int color){super(c);name=n;this.color=color;setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        void line(Canvas c,float x,float y,float a,float b){c.drawLine(x,y,a,b,p);}
        @Override protected void onDraw(Canvas c){super.onDraw(c);float s=Math.min(getWidth(),getHeight())/24f;c.save();c.translate((getWidth()-24*s)/2,(getHeight()-24*s)/2);c.scale(s,s);p.setColor(color);p.setStrokeWidth(1.75f);p.setStyle(Paint.Style.STROKE);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);
            switch(name){
                case "home": {Path t=new Path();t.moveTo(3,10);t.lineTo(12,3);t.lineTo(21,10);t.lineTo(19,10);t.lineTo(19,21);t.lineTo(5,21);t.lineTo(5,10);t.close();c.drawPath(t,p);c.drawRect(10,15,14,21,p);break;}
                case "camera":c.drawRoundRect(3,6,21,20,3,3,p);c.drawCircle(12,13,4,p);line(c,8,6,9,3);line(c,9,3,15,3);line(c,15,3,16,6);break;
                case "video":c.drawRoundRect(2,6,15,18,2,2,p);Path q=new Path();q.moveTo(15,10);q.lineTo(22,6);q.lineTo(22,18);q.lineTo(15,14);c.drawPath(q,p);break;
                case "folder":{Path q2=new Path();q2.moveTo(2,6);q2.lineTo(9,6);q2.lineTo(11,9);q2.lineTo(22,9);q2.lineTo(22,20);q2.lineTo(2,20);q2.close();c.drawPath(q2,p);break;}
                case "upload":line(c,12,16,12,3);line(c,7,8,12,3);line(c,17,8,12,3);c.drawRoundRect(3,14,21,22,2,2,p);break;
                case "image":c.drawRoundRect(3,3,21,21,3,3,p);c.drawCircle(8,8,2,p);line(c,4,18,10,12);line(c,10,12,14,16);line(c,14,16,18,11);line(c,18,11,21,14);break;
                case "settings":c.drawCircle(12,12,7,p);c.drawCircle(12,12,3,p);for(int i=0;i<8;i++){double a=i*Math.PI/4;line(c,12+(float)Math.cos(a)*8,12+(float)Math.sin(a)*8,12+(float)Math.cos(a)*10,12+(float)Math.sin(a)*10);}break;
                case "qr":for(int[] a:new int[][]{{3,3},{15,3},{3,15}}){c.drawRect(a[0],a[1],a[0]+6,a[1]+6,p);c.drawPoint(a[0]+3,a[1]+3,p);}line(c,15,15,15,21);line(c,15,21,21,21);line(c,21,15,21,18);break;
                case "phone":c.drawRoundRect(6,2,18,22,3,3,p);line(c,10,5,14,5);line(c,10,19,14,19);break;
                case "key":c.drawCircle(7,8,4,p);line(c,10,11,21,22);line(c,17,18,20,15);line(c,19,20,22,17);break;
                case "refresh":c.drawArc(4,4,20,20,30,295,false,p);line(c,20,3,20,10);line(c,20,10,13,10);break;
                case "cloud":{Path q3=new Path();q3.moveTo(6,19);q3.cubicTo(-1,19,0,9,7,9);q3.cubicTo(8,1,19,2,19,10);q3.cubicTo(26,11,24,19,18,19);q3.close();c.drawPath(q3,p);break;}
                default:c.drawRoundRect(5,2,19,22,2,2,p);line(c,8,9,16,9);line(c,8,13,16,13);line(c,8,17,14,17);
            }c.restore();}
    }
    static View icon(Context c,String name,int color,int bg,int size){android.widget.FrameLayout f=new android.widget.FrameLayout(c);f.setBackground(shape(c,bg,14));Glyph g=new Glyph(c,name,color);android.widget.FrameLayout.LayoutParams p=new android.widget.FrameLayout.LayoutParams(dp(c,24),dp(c,24),Gravity.CENTER);f.addView(g,p);f.setLayoutParams(new LinearLayout.LayoutParams(dp(c,size),dp(c,size)));return f;}
}
