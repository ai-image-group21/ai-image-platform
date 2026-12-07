const $=id=>document.getElementById(id);
let offset=0, timer, delay=3000, pending=null, busy=false;
const labels={queued:'排隊中',running:'正在生成',succeeded:'已完成',failed:'生成失敗'};
const message=text=>{$('message').textContent=text;};
async function api(path,options={}){
 const response=await fetch(path,{...options,headers:{'Content-Type':'application/json','X-Studio-Request':'1',...options.headers}});
 if(!response.ok){let error;try{error=await response.json();}catch{error={detail:'請求失敗'};}throw new Error(typeof error.detail==='string'?error.detail:`請求失敗 (${response.status})`);}
 return response.json();
}
function showStudio(logged){$('studio').hidden=!logged;$('login').hidden=logged;$('logout').hidden=!logged;}
function element(tag,text,className){const el=document.createElement(tag);if(text)el.textContent=text;if(className)el.className=className;return el;}
async function act(fn){try{await fn();}catch(error){message(error.message);}}
async function refresh(){
 clearTimeout(timer);if(document.hidden)return;
 const health=await api('/api/health');$('health').textContent=health.workerReady?'生成服務已就緒':'模型載入中／工作者離線';
 const rows=await api(`/api/jobs?offset=${offset}`);$('gallery').replaceChildren();
 $('previous').disabled=offset===0;$('next').disabled=rows.length<20;
 for(const job of rows){
  const card=element('article',null,'card');card.append(element('span',labels[job.status]||job.status,'badge'));
  if(job.status==='succeeded'){const img=element('img');img.src=`/api/jobs/${job.id}/image`;img.alt=job.prompt;img.width=512;img.height=512;img.loading='lazy';card.append(img);}
  card.append(element('p',job.prompt),element('small',`種子 ${job.seed} · ${new Date(job.created*1000).toLocaleString()}`));
  if(job.error)card.append(element('p',job.error));
  const actions=element('div',null,'actions');
  if(job.status==='succeeded'){
   const download=element('a','下載');download.href=`/api/jobs/${job.id}/image`;download.download=`${job.id}.png`;actions.append(download);
   for(const [text,fn] of [['分享',async()=>{const s=await api(`/api/jobs/${job.id}/share`,{method:'POST'});message('分享連結（24 小時有效）：'+location.origin+s.path);}],['撤銷分享',async()=>{await api(`/api/jobs/${job.id}/share`,{method:'DELETE'});message('此圖片的分享已全部撤銷。');}]]){const b=element('button',text,'secondary');b.onclick=()=>act(fn);actions.append(b);}
  }
  if(['succeeded','failed'].includes(job.status)){const b=element('button','刪除','secondary');b.onclick=()=>act(async()=>{if(confirm('刪除這張圖片與分享？')){await api(`/api/jobs/${job.id}`,{method:'DELETE'});await refresh();}});actions.append(b);}
  card.append(actions);$('gallery').append(card);
 }
 const latest=rows.find(j=>j.status==='succeeded');
 if(latest){const img=element('img');img.src=`/api/jobs/${latest.id}/image`;img.alt=latest.prompt;img.width=512;img.height=512;$('preview').replaceChildren(img);}
 const active=rows.some(j=>['queued','running'].includes(j.status));
 $('submit').disabled=busy||active||!health.workerReady;
 if(active){delay=Math.min(delay+1000,15000);timer=setTimeout(()=>act(refresh),delay);}
 else if(!health.workerReady){timer=setTimeout(()=>act(refresh),15000);}
}
$('loginForm').onsubmit=e=>{e.preventDefault();act(async()=>{const values=Object.fromEntries(new FormData(e.target));await api('/api/login',{method:'POST',body:JSON.stringify(values)});e.target.reset();showStudio(true);message('');await refresh();});};
$('logout').onclick=()=>act(async()=>{await api('/api/logout',{method:'POST'});clearTimeout(timer);showStudio(false);$('gallery').replaceChildren();$('preview').replaceChildren();message('已登出');});
$('generate').onsubmit=e=>{e.preventDefault();if(busy)return;act(async()=>{
 const body={prompt:$('prompt').value.trim(),seed:Number($('seed').value)};const text=JSON.stringify(body);
 if(!pending||pending.text!==text)pending={text,key:crypto.randomUUID()};
 busy=true;$('submit').disabled=true;
 try{await api('/api/jobs',{method:'POST',headers:{'Idempotency-Key':pending.key},body:text});pending=null;message('已加入任務，完成後可在創作紀錄下載。');offset=0;delay=3000;}
 finally{busy=false;$('submit').disabled=false;}
 await refresh();
});};
$('refresh').onclick=()=>act(refresh);$('previous').onclick=()=>{offset=Math.max(0,offset-20);act(refresh);};$('next').onclick=()=>{offset+=20;act(refresh);};
document.addEventListener('visibilitychange',()=>{clearTimeout(timer);if(!document.hidden&&!$('studio').hidden)act(refresh);});
act(async()=>{try{await api('/api/me');showStudio(true);await refresh();}catch{showStudio(false);const h=await api('/api/health');$('health').textContent=h.workerReady?'生成服務已就緒':'模型尚未就緒';}});
