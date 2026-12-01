package com.nexus.anatomy;
import android.app.Activity;
import android.os.Bundle;
import android.webkit.*;
public class MainActivity extends Activity {
 @Override public void onCreate(Bundle b) {
 super.onCreate(b);
 WebView w=new WebView(this);
 w.getSettings().setJavaScriptEnabled(true);
 w.getSettings().setDomStorageEnabled(true);
 w.getSettings().setAllowFileAccess(false);
 w.getSettings().setAllowContentAccess(false);
 w.setWebViewClient(new WebViewClient(){
 @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r){
 android.net.Uri u=r.getUrl();
 if(!"https".equals(u.getScheme()) || !"app.local".equals(u.getHost())) return new WebResourceResponse("text/plain","UTF-8",new java.io.ByteArrayInputStream(new byte[0]));
 String p=u.getPath();
 if(p==null || p.contains("..")) return null;
 try {String m=p.endsWith(".js")?"text/javascript":p.endsWith(".glb")?"model/gltf-binary":p.endsWith(".html")?"text/html":"application/octet-stream";
 return new WebResourceResponse(m,null,getAssets().open(p.substring(1)));}catch(Exception e){return null;}
 }
 });
 setContentView(w); w.loadUrl("https://app.local/index.html");
 }
}