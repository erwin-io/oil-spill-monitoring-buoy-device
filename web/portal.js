(function(){
var submitting=false, refreshing=false, timer, generation=0, reconnect=false;
function notify(message,ok,persistent){
  var n=document.getElementById("notice");
  clearTimeout(timer);n.className=ok?"":"error";n.hidden=false;
  document.getElementById("notice-text").textContent=message;
  if(!persistent)timer=setTimeout(function(){n.hidden=true;},ok?4500:7000);
}
async function request(url,options){
  var c=new AbortController(),t=setTimeout(function(){c.abort();},45000);
  try{return await fetch(url,Object.assign({cache:"no-store",signal:c.signal},options));}
  finally{clearTimeout(t);}
}
async function refresh(){
  if(submitting||refreshing||reconnect||document.hidden)return;
  var old=document.getElementById("operations");if(!old)return;
  refreshing=true;var g=generation;
  try{
    var response=await request("/status");
    if(!response.ok)throw Error("Status unavailable");
    var doc=new DOMParser().parseFromString(await response.text(),"text/html");
    var next=doc.getElementById("operations");
    if(next&&!submitting&&g===generation){
      if(old.getAttribute("data-key")!==next.getAttribute("data-key"))old.replaceWith(next);
      else{
        ["#status-message","#last-oil-check","#last-oil-time"].forEach(function(id){
          var msg=old.querySelector(id),src=next.querySelector(id);
          if(msg&&src)msg.textContent=src.textContent;
        });
      }
    }
  }catch(e){/* Status polling never resubmits or erases the dashboard. */}
  finally{refreshing=false;}
}
document.addEventListener("DOMContentLoaded",function(){
  document.getElementById("notice-close").addEventListener("click",function(){document.getElementById("notice").hidden=true;clearTimeout(timer);});
  document.addEventListener("click",function(e){
    if(e.target.id==="refresh-status"){e.preventDefault();if(reconnect){location.replace("/");return;}refresh();}
  });
  document.addEventListener("submit",async function(e){
    var form=e.target;if(form.tagName!=="FORM")return;
    e.preventDefault();if(submitting||reconnect){notify(reconnect?"Reconnect to BlueGuard and reload the page first.":"A request is already being sent.",false,reconnect);return;}
    submitting=true;generation++;
    var btn=form.querySelector('button:not([type="button"])');
    var original=btn?btn.textContent:"";if(btn){btn.disabled=true;btn.textContent="Saving...";}
    try{
      var response=await request(form.getAttribute("action"),{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},body:new URLSearchParams(new FormData(form)).toString()});
      var result=await response.json();
      if(!response.ok||!result.ok){notify(result.message||"Request rejected.",false,false);return;}
      reconnect=!!result.reconnect;
      notify(result.message,true,reconnect);
      if(form.getAttribute("action")==="/control")form.reset();
      else form.querySelectorAll(".password-row").forEach(function(row){
        var input=row.querySelector("input"),button=row.querySelector("button");
        input.value="";input.type="password";button.textContent="Show";button.setAttribute("aria-pressed","false");
      });
    }catch(e){notify("No confirmation received. Check the device status before retrying; the request may have succeeded.",false,false);}
    finally{if(btn){btn.disabled=false;btn.textContent=original;}submitting=false;if(!reconnect)refresh();}
  });
  if(document.getElementById("notice").getAttribute("data-initial")==="yes"){
    var n=document.getElementById("notice");notify(document.getElementById("notice-text").textContent,n.className!=="error",n.getAttribute("data-reconnect")==="yes");
    reconnect=n.getAttribute("data-reconnect")==="yes";
  }
  if(location.search)history.replaceState(null,"","/");
  setInterval(refresh,5000);
});
})();
