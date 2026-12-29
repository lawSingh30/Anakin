'use strict';
const $=q=>document.querySelector(q), input=$('#input'), dialog=$('dialog'), area=$('article'), scrollBox=$('#scroll')
const token=location.hash.slice(1)||sessionStorage.key9
sessionStorage.key9=token
history.replaceState(null,'','/')
const paths={
mark:'M2 19 11 4Q12 2 13 4L22 19H17L12 10 7 19Z M10 19 12 15 14 19Z',
plus:'M12 4V20M4 12H20',menu:'M3 4H21V20H3Z M9 4V20',
folder:'M2 6Q2 4 4 4H9L12 7H20Q22 7 22 9V18Q22 20 20 20H4Q2 20 2 18Z M3 10H21',
mic:'M9 5A3 3 0 0 1 15 5V12A3 3 0 0 1 9 12Z M5 11A7 7 0 0 0 19 11M12 18V22',
tasks:'M9 5H21M9 12H21M9 19H21M2 4L4 6 7 2M2 11L4 13 7 9M2 18L4 20 7 16',
settings:'M3 6H9M13 6H21M3 18H13M17 18H21M9 3H13V9H9ZM13 15H17V21H13Z',
up:'M12 20V4M5 11L12 4 19 11',stop:'M5 5H19V19H5Z',
chat:'M4 4H20V17H10L4 21Z',wave:'M3 10V14M8 5V19M13 2V22M18 6V18M22 10V14'}
const icon=k=>'<svg aria-hidden="true" viewBox="0 0 24 24" fill="'+(k==='mark'||k==='stop'?'currentColor':'none')+'" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[k]+'"/></svg>'
const I=k=>'<i>'+icon(k)+'</i>'
document.querySelectorAll('[data-i]').forEach(e=>e.innerHTML=icon(e.dataset.i))
const E=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;')
const btn=(a,t,c='')=>'<button data-act="'+E(a)+'" class="'+c+'">'+t+'</button>'
const row=s=>'<div class="row">'+s+'</div>'
const panel=s=>'<div class="panel">'+s+'</div>'
const muted=s=>'<div class="muted">'+s+'</div>'
const md=s=>E(s).split('\x60\x60\x60').map((t,i)=>i%2?'<pre><code>'+t+'</code></pre>':t.replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>').replace(/\x60([^\x60\n]+)\x60/g,'<code>$1</code>').replace(/^#{1,3} (.*)$/gm,'<h3>$1</h3>')).join('')
let S, page='Voice', focusId='', health={models:[],state:'checking'}, audit={}, ticket, toastTimer, voice='', recording='', running=false, request=0, editId='', drafts={}, expiry, cloudPreview=null
const narrow=matchMedia('(max-width:740px)')
function adapt(){document.body.classList.toggle('fold',narrow.matches)}
adapt();narrow.onchange=adapt
async function api(route,data={}){
 const r=await fetch('/'+route,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(data)})
 const result=await r.json()
 if(!r.ok)throw Error(result.error||'Session unavailable. Reopen ANAKIN.')
 return result
}
function notice(t){const el=dialog.open?$('#error'):$('#toast');el.hidden=false;el.textContent=t;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,5000)}
window.onunhandledrejection=e=>notice(e.reason.message||'Connection lost')
const task=id=>S.tasks.find(t=>t.id===id)
const card=t=>panel('<div class="tag">TASK &nbsp; / &nbsp; '+E(t.state.toUpperCase())+'</div><h3>'+E(t.name)+'</h3>'+muted(E(t.objective))+
 row(btn('view:'+t.id,t.state==='draft'?'Review draft →':'View progress →')))
function timeline(){
 let html='', cards=Object.entries(S.cards).sort((a,b)=>a[1]-b[1])
 function addBefore(n){while(cards.length&&cards[0][1]<n){const t=task(cards.shift()[0]);if(t)html+=card(t)}}
 for(const m of S.messages){
  addBefore(m.id)
  html+=m.role==='user'?'<div class="bubble">'+E(m.content)+'</div>':'<div class="reply"><div class="signature">'+I('mark')+'Anakin</div>'+md(m.content)+(m.status==='complete'?'':muted(m.status==='streaming'?'Composing…':m.status))+'</div>'
 }
 addBefore(Infinity)
 if(S.results.chat?.error)html+=panel(E(S.results.chat.error))
 area.className=html?'':'welcome'
 return html||I('mark')+'<h1>What’s on your mind?</h1><p>Start a conversation, shape a plan, or explore a workspace.</p><div class="starters">'+
 [['plan','tasks','Make a plan','Build a checklist'],['research','folder','Review a folder','Find next steps'],['Voice','wave','Use your voice','Dictate a draft']].map(([a,i,t,d])=>btn(a,I(i)+'<b>'+t+'</b>'+muted(d))).join('')+'</div>'
}
function scope(t){
 if(t.kind==='cloud_research')return E(t.folder)+'<br>Review exact filtered excerpts before sending to NVIDIA NIM · '+E(t.model)+'.'
 return t.kind==='plan'?'Checklist only. Steps are never executed.':E(t.folder)+'<br>'+(t.kind==='inventory'?'Names and extensions only · 500 entries · 5 levels':'Read eligible text · 8 files · 8 KB each · 12 KB included · 3 levels. Send excerpts and objective to local '+E(t.model)+'. Sensitive filters are limited. Choose a safe folder.')
}
function detail(t){
 const steps=JSON.parse(t.steps), r=JSON.parse(t.result)||{}, done=steps.filter(s=>s.done).length
 let ops=''
 if(['draft','paused','ready','failed'].includes(t.state))ops+=btn('edit','Edit')
 if(t.state==='draft')ops+=t.kind==='cloud_research'?btn('preview-cloud','Preview text to share','primary'):btn('approve','Approve once','primary')
 if(['queued','running','ready'].includes(t.state))ops+=btn('pause','Pause')
 if(['paused','queued','running'].includes(t.state)&&(t.kind!=='cloud_research'||t.result))ops+=btn('resume','Resume')
 if(!['failed','completed','cancelled'].includes(t.state))ops+=btn('cancel','Cancel')
 return btn('Tasks','← All tasks')+'<h2>'+E(t.name)+'</h2><div class="tag">'+E(t.kind==='cloud_research'?'NVIDIA research':t.kind)+' · '+E(t.state)+' · '+done+'/'+steps.length+' checked</div><p>'+E(t.objective)+'</p>'+panel('<h3>Scope</h3>'+scope(t)+row(ops))+
 (r.error?panel(E(r.error)+' · Edit to retry.'):r.summary?panel(E(r.summary)+(r.partial?muted('Partial coverage'):'')+(r.sources||[]).map((s,i)=>muted((i+1)+' · '+E(s.file)+':'+s.start+'–'+s.end)).join('')):r.files?panel(r.count+' files '+E(JSON.stringify(r.types))+(r.partial?' · partial':'')+'<pre>'+E(r.files.join('\n'))+'</pre>'):'')+
 steps.map((s,i)=>'<button class="step '+(s.done?'done':'')+'" data-act="mark:'+i+'" '+(t.state==='ready'?'':'disabled')+'>'+(s.done?'☑ ':'☐ ')+E(s.text)+'</button>').join('')+
 '<h3>Activity</h3>'+t.events.map(e=>muted(E(e.at)+' UTC · '+E(e.state))).join('')
}
function tasks(){
 if(task(focusId))return detail(task(focusId))
 return '<h2>Your tasks</h2>'+row(btn('plan','+ New plan','primary')+btn('research','Local research')+btn('cloud_research','NVIDIA research…')+btn('inventory','Inventory'))+
 (S.tasks.map(card).join('')||panel('Your reviewed checklists and workspace reports will appear here.'))+
 '<h3>Sample reports</h3>'+btn('sample:authorize','Authorize built-in number report')+S.samples.map(t=>panel(E(t.state)+' · '+t.checkpoint+'/6 '+E(t.result)+row(({pending:['approve','deny'],queued:['pause','cancel'],running:['pause','cancel'],paused:['resume','cancel']}[t.state]||[]).map(a=>btn('sample:'+a+':'+t.id,a)).join('')))).join('')
}
function settings(){
 const c=S.connection, test=S.results.test_nim, testing=S.jobs.includes('test_nim')
 const keyState={none:'API key missing',session:'Key held for this session',windows:'Key protected by Windows',unavailable:'Saved key could not be unlocked'}[c.credential]
 const catalogue=c.catalogue.map(m=>'<option value="'+E(m)+'">'+E(m)+'</option>').join('')
 const profile=panel('<h3>Profile</h3><label>Preferred name<input id="ownerName" maxlength="48" value="'+E(S.profile.name)+'"></label>'+
 '<label class="check"><input id="shareName" type="checkbox" '+(S.profile.share?'checked':'')+'>Include my name in assistant requests</label>'+btn('save-profile','Save profile'))
 const nvidia=panel('<h3>NVIDIA NIM</h3>'+muted('Internet required · '+keyState)+
  '<label>Provider for new chats<select id="provider"><option value="nim" '+(c.provider==='nim'?'selected':'')+'>NVIDIA NIM</option><option value="local" '+(c.provider==='local'?'selected':'')+'>Local / offline</option></select></label>'+
  '<label>Model ID<input id="nimModel" list="catalogue" value="'+E(c.nim_model)+'" maxlength="150"><datalist id="catalogue">'+catalogue+'</datalist></label>'+
  row(btn('save-connection','Save provider and model'))+
  '<label>NVIDIA API key<input id="secret" type="password" autocomplete="off" spellcheck="false" maxlength="512" placeholder="Enter your existing developer key"></label>'+
  '<label class="check"><input id="remember" type="checkbox">Remember for this Windows user</label>'+
  row(btn('save-key','Save or replace key')+btn('forget-key','Forget key')+
      (testing?btn('stop-test','Cancel test'):btn('test-nim','Test saved connection','primary')))+
  '<p class="muted">The test sends “Reply with only OK.” using the saved model and key. Access and quotas depend on your NVIDIA account.</p>'+
  (testing?muted('Waiting for NVIDIA…'):test?muted(E(test.error||test.value)):''))
 return '<h2>Settings & readiness</h2>'+nvidia+profile+panel('<h3>Local model</h3>'+E(S.model)+' · '+E(health.state)+
 (health.models.length?'<label>Installed models<select id="choose"><option disabled selected>Choose a model</option>'+health.models.map(m=>'<option>'+E(m)+'</option>').join('')+'</select></label>':'<p>Ollama is unavailable. Offline checklists still work.</p>')+btn('refresh','Refresh checks'))+
 panel('<h3>On this PC</h3>'+ (Object.entries(audit).map(([k,v])=>'<p><b>'+k+'</b><br>'+E(v)+'</p>').join('')||'Checking Windows components…'))+
 '<h3>Action history</h3>'+(S.history.map(e=>muted(E(e.timestamp)+' · '+E(e.action)+' · '+E(e.status))).join('')||muted('No application requests yet.'))
}
let voiceSession=false, voiceTurn=null, voiceResult=null, stopped=false, selectedEvent=null
const eventNames={listen:'Speech capture',speak:'Playback',nim:'NVIDIA response',chat:'Response',voice:'Speech',research:'Workspace research',weather:'Weather lookup',action:'Windows action'}
function eventLabel(e){return (eventNames[e.kind]||e.kind)+' · '+e.status}
function studio(){
 const job=S.voice_job, busy=S.jobs.includes('chat')
 const last=[...S.messages].reverse().find(m=>m.role==='assistant')
 const failure=S.results.voice?.error||S.results.chat?.error
 const mode=job?.type==='listen'?'listening':job?.type==='speak'?'speaking':busy?'working':stopped?'stopped':failure?'error':voice?'review':'idle'
 const label={listening:'Listening and recognizing · '+Math.min(15,Math.ceil(job?.elapsed||0))+'s',speaking:'Playback active',working:'Preparing response',error:failure,stopped:'Stopped · microphone off',review:'Review transcript · microphone off',idle:'Microphone off'}[mode]
 const events=S.activity.slice(0,5)
 const active=S.activity.find(e=>e.id===selectedEvent)
 const output=active?.message&&S.messages.find(m=>m.id===active.message&&m.status==='complete')?.content
 const inspector=active?'<div class="event-detail" role="region" aria-label="Activity detail">'+
  '<strong>'+E(eventLabel(active))+'</strong>'+muted(E(active.created)+' UTC')+
  muted(active.kind==='nim'?'NVIDIA NIM · '+(active.status==='started'?'Request queued for generation.':'Conversation response.'):'Recorded by ANAKIN in this conversation.')+
  (output?'<p>'+E(output.slice(0,450))+'</p>':'')+btn('event:0','Close detail')+'</div>':''
 return '<div class="core-home" data-mode="'+mode+'"><div class="core-heading"><h1>Anakin</h1><div class="core-status" role="status">'+E(label)+'</div></div>'+
 '<div class="core-stage"><canvas id="particle-core" aria-hidden="true"></canvas><div class="event-orbit">'+
 events.map(e=>'<button class="event-dot" data-act="event:'+e.id+'" aria-label="'+E(eventLabel(e))+'" title="'+E(eventLabel(e))+'"></button>').join('')+'</div>'+inspector+'</div>'+
 '<div class="core-actions">'+btn('listen',I('mic')+'Talk','primary')+btn('voice-stop','Stop')+
 (last?.status==='complete'?btn('speak','Read reply'):'')+'</div>'+
 '<div class="core-tools">'+btn('session',voiceSession?'End conversation session':'Enable conversation session')+
 btn('motion',localStorage.anakinMotion==='off'?'Enable motion':'Reduce motion')+'</div>'+
 (voice?'<label>Transcript review<textarea id="review" rows="2" maxlength="4000">'+E(voice)+'</textarea></label>'+btn('voice-send','Send transcript','primary'):'')+
 (last?.content?'<p class="voice-caption">'+E(last.content)+'</p>':'')+
 (S.activity.length?'<details class="core-events" '+(active?'open':'')+'><summary>Activity</summary>'+S.activity.map(e=>btn('event:'+e.id,E(eventLabel(e)))).join('')+'</details>':'')+'</div>'
}
function render(reset=false){
 const live=S.jobs.includes('chat'), ok=health.models.includes(S.model), cloud=S.connection.room_provider==='nim'
 const cloudKey=['session','windows'].includes(S.connection.credential)
 $('#title').textContent=page
 $('#model').textContent=cloud?(cloudKey?'NVIDIA NIM':'NVIDIA · Set up') : ok?S.model:health.state==='checking'?'Checking…':'Offline · Setup'
 $('#connection').textContent=cloud?'NVIDIA · Internet required':ok?'Local model ready':'Local model offline'
 for(const el of [$('#connection'),$('#model')])el.classList.toggle('online',ok)
 $('nav').innerHTML=['Chat','Tasks','Voice'].map((p,i)=>btn(p,I(['chat','tasks','wave'][i])+p,page===p?'active':'')).join('')
 $('#rooms').innerHTML=S.rooms.map(r=>btn('room:'+r.id,'<span>'+E(r.title)+'</span><span class="room-provider">'+(r.provider==='nim'?'NIM':'Local')+'</span>',S.room===r.id?'active':'')).join('')
 $('#dock').hidden=!['Chat','Voice'].includes(page)
 document.body.classList.toggle('voice-home',page==='Voice')
 $('#privacy').hidden=!cloud
 $('#privacy').textContent='NVIDIA NIM receives this message and up to 12 completed exchanges (12,000 characters) from this chat.'
 input.placeholder=cloud?'Message NVIDIA NIM…':'Ask Anakin anything…'
 $('#send').innerHTML=I(live?'stop':'up')
 $('#send').title=live?'Stop':'Send (Enter)'
 $('#send').ariaLabel=live?'Stop':'Send'
 $('#status').textContent=live?(S.messages.at(-1)?.content?'Streaming · Esc stops':'Waiting for first text · Esc stops'):S.results.chat?.error?'Reply failed · See details':S.results.chat?.value||(cloud?(cloudKey?'Internet required':'Add your key in Settings'):!ok?'Plans work offline':'Shift + Enter for a new line')
 const follow=scrollBox.scrollHeight-scrollBox.scrollTop-scrollBox.clientHeight<60
 area.className=''
 area.innerHTML=page==='Chat'?timeline():page==='Tasks'?tasks():page==='Voice'?studio():settings()
 if(reset||follow&&page==='Chat')scrollBox.scrollTop=page==='Chat'?scrollBox.scrollHeight:0
}
async function sync(reset=false){
 const seq=++request, next=await api('state')
 if(seq!==request)return
 const changed=JSON.stringify(S)!==JSON.stringify(next)
 S=next
 if(!S.voice_job)recording=''
 const result=S.results.voice
 if(result?.run&&result.run!==voiceResult){
  voiceResult=result.run
  if(page==='Voice'&&result.operation==='listen'&&result.value?.text){
   voice=result.value.text
   requestAnimationFrame(()=>$('#review')?.scrollIntoView({block:'nearest'}))
   if(voiceSession&&!input.value&&document.hasFocus())queueMicrotask(()=>submitVoice(true))
  }
 }
 if(voiceTurn&&page==='Voice'&&voiceSession&&S.results.chat?.message===voiceTurn){
  voiceTurn=null
  if(!S.results.chat.error&&document.hasFocus())queueMicrotask(()=>act('speak'))
 }
 if(reset||changed&&!document.activeElement?.closest('#secret,#nimModel,#provider,#remember'))render(reset)
}
async function check(){
 health=await api('health')
 if(S&&!document.activeElement?.closest('#secret,#nimModel,#provider,#remember'))render()
 audit=await api('audit')
 if(page==='Settings'&&!document.activeElement?.closest('#secret,#nimModel,#provider,#remember'))render()
}
async function deny(){
 clearTimeout(expiry);$('#preview').innerHTML=''
 if(ticket){ticket=null;await api('deny')}
}
async function go(p,id=''){
 await deny()
 if(page==='Voice'&&p!=='Voice'){voiceSession=false;voiceTurn=null;if(recording||S.voice_job){recording='';await api('quiet')}}
 page=p;focusId=id
 if(narrow.matches)adapt()
 render(true)
 await sync(true)
 if(page==='Chat')input.focus()
}
function editor(t){
 dialog.dataset.source=t.fromChat?input.value:'';editId=t.id||''
 dialog.dataset.flow='editor'
 const lines=t.id?JSON.parse(t.steps).map(s=>s.text):t.steps||[]
 $('#modal').innerHTML='<h2>'+({plan:'Plan',inventory:'Inventory',research:'Local research',cloud_research:'NVIDIA research'}[t.kind])+' draft</h2>'+
 '<label>Name<input id="name" maxlength="100" value="'+E(t.name)+'"></label><label>Objective<textarea id="objective" rows="2" maxlength="4000">'+E(t.objective)+'</textarea></label>'+
 (t.kind==='plan'?'<label>Steps · one per line<textarea id="steps" rows="5" placeholder="Leave blank for basic steps">'+E(lines.join('\n'))+'</textarea></label>'+(S.connection.provider==='nim'?btn('suggest-cloud','Suggest with NVIDIA…'):btn('suggest','Suggest with local model')):
 '<label>Local folder · paste full path<input id="folder" value="'+E(t.folder)+'"></label>'+btn('browse','Choose folder')+muted('Review the exact scope in Tasks before approving.'))+
 '<p id="error" role="status"></p>'+row(btn('dismiss','Discard')+btn('save','Save draft','primary'))
 dialog.dataset.kind=t.kind;dialog.dataset.rev=t.revision||0;dialog.showModal()
}
async function send(){
 if(running)return
 if(S.jobs.includes('chat')){await api('stop');return sync()}
 const text=input.value.trim(), startRoom=S.room
 if(!text||ticket)return
 running=true
 try{
 const r=await api('send_room',{text,room:startRoom})
 if(S.room!==startRoom||!['Chat','Voice'].includes(page))return r.ticket?api('deny'):undefined
 if(r.unavailable){notice(r.unavailable);return sync()}
 if(r.ticket){
  if(input.value.trim()!==text||!['Chat','Voice'].includes(page)||S.room!==startRoom)return api('deny')
  ticket=r.ticket
  $('#preview').innerHTML=row('Open '+E(r.app)+' without a file · 30s '+btn('yes','Approve once','primary')+btn('no','Cancel'))
  expiry=setTimeout(deny,30000)
 }else if(r.kind){editor({...r,fromChat:true});if(r.kind==='plan'&&S.connection.provider==='local'&&health.models.includes(S.model))act('suggest')}
 else{if(input.value.trim()===text)input.value='';await sync(true);return r.message}
 }finally{running=false}
}
async function submitVoice(auto=false){
 if(!voice.trim()||running||S.jobs.includes('chat')||S.voice_job||ticket)return
 if(auto&&(!voiceSession||page!=='Voice'||!document.hasFocus()||input.value))return
 if(input.value.trim()&&!confirm('Replace the current text draft with this transcript?'))return
 input.value=voice
 const reply=await send()
 if(reply){voice='';if(auto&&voiceSession)voiceTurn=reply;render()}
}
async function act(a){
 const [cmd,id,extra]=a.split(':'), t=task(focusId)
 if(cmd==='event'){selectedEvent=Number(id)||null;render();if(selectedEvent)$('.event-detail')?.scrollIntoView({block:'nearest'});return}
 if(cmd==='motion'){localStorage.anakinMotion=localStorage.anakinMotion==='off'?'on':'off';render();return}
 if(cmd==='save-profile'){await api('profile',{name:$('#ownerName').value,remember:$('#shareName').checked});return sync(true)}
 if(cmd==='voice-send')return submitVoice()
 if(cmd==='voice-stop'){
  voiceTurn=null;stopped=true;recording=''
  await Promise.all([api('quiet'),api('stop')]);return sync(true)
 }
 if(cmd==='session'){
  if(voiceSession){voiceSession=false;return act('voice-stop')}
  if(!confirm('Enable this session? Each Talk press can send the recognized transcript to this conversation and read its reply aloud.'))return
  voiceSession=true;stopped=false;render();return
 }
 if(['Chat','Tasks','Voice','Settings'].includes(cmd))return go(cmd)
 if(cmd==='view')return go('Tasks',id)
 if(['plan','inventory','research','cloud_research'].includes(cmd))return editor({kind:cmd})
 if(cmd==='browse'){
  const box=$('#folder'), result=await api('browse')
  if(box.isConnected&&dialog.open&&result.folder)box.value=result.folder
  return
 }
 if(cmd==='edit')return editor(t)
 if(cmd==='dismiss')return dialog.close()
 if(cmd==='save'){
  const r=await api('save',{id:editId,revision:+dialog.dataset.rev,kind:dialog.dataset.kind,name:$('#name').value,objective:$('#objective').value,steps:$('#steps')?.value||'',folder:$('#folder')?.value||''})
  dialog.close();if(page==='Chat'&&dialog.dataset.source&&dialog.dataset.source===input.value)input.value=''
  return go('Tasks',r.id)
 }
 if(cmd==='suggest'||cmd==='suggest-cloud'){
  const box=$('#steps'), old=box.value, text=$('#objective').value
  if(!text.trim())return notice('Enter the objective first.')
  if(cmd==='suggest-cloud'&&!confirm('Send this objective to NVIDIA NIM?\n\n'+text))return
  await api(cmd==='suggest-cloud'?'suggest_cloud':'suggest',{text});notice('Drafting steps…')
  while(box.isConnected&&dialog.open){
   await new Promise(r=>setTimeout(r,300))
   const s=await api('state')
   if(!dialog.open||!box.isConnected)return
   if(!s.jobs.includes('plan')){
    if(s.results.plan?.error)return notice(s.results.plan.error)
    if(box.value===old&&$('#objective').value===text&&s.results.plan)box.value=s.results.plan.value.join('\n')
    return
   }
  }return
 }
 if(cmd==='new'||cmd==='room'){
  if(cmd==='new'&&S.connection.provider==='nim'&&!confirm('Create a NVIDIA NIM chat? Sending will share your message and up to 12 completed exchanges (12,000 characters) from this chat with NVIDIA. Older local chats stay separate.'))return
  voiceSession=false;voiceTurn=null;voice='';selectedEvent=null;drafts[S.room]=input.value;await api(cmd==='new'?'new':'switch',cmd==='new'?{}:{id})
  await go('Chat');input.value=drafts[S.room]||'';return
 }
 if(cmd==='preview-cloud'){
  const reviewed=await api('preview_research',{id:t.id,revision:t.revision})
  const payload=JSON.parse(reviewed.messages[1].content)
  cloudPreview={id:t.id,revision:t.revision,ticket:reviewed.ticket}
  dialog.dataset.flow='research'
  $('#modal').innerHTML='<h2>Review text for NVIDIA</h2>'+muted('Model '+E(reviewed.model)+' · Approval expires in two minutes.')+
    '<h3>Objective</h3><p>'+E(payload.objective)+'</p>'+
    Object.entries(payload.files).map(([file,lines])=>'<h3>'+E(file)+'</h3><pre>'+E(lines.map(line=>line.line+'  '+line.text).join('\n'))+'</pre>').join('')+
    '<details><summary>System instruction</summary><p>'+E(reviewed.messages[0].content)+'</p></details>'+
    '<p id="error" role="status"></p>'+row(btn('dismiss','Discard')+btn('send-cloud-research','Send reviewed text once','primary'))
  dialog.showModal();return
 }
 if(cmd==='send-cloud-research'){
  if(!cloudPreview)return
  await api('consent_research',cloudPreview)
  cloudPreview=null;dialog.close();return sync()
 }
 if(cmd==='save-connection'){await api('connection',{provider:$('#provider').value,model:$('#nimModel').value.trim()});notice('Provider and model saved');return sync(true)}
 if(cmd==='save-key'){
  const field=$('#secret'), secret=field.value
  field.value=''
  await api('key',{secret,remember:$('#remember').checked})
  return sync(true)
 }
 if(cmd==='forget-key'){await api('forget');return sync(true)}
 if(cmd==='test-nim'){
  if(!confirm('Send the neutral test request to NVIDIA with the saved key and model?'))return
  await api('test_nim');return sync(true)
 }
 if(cmd==='stop-test'){await api('stoptest');return sync(true)}
 if(cmd==='refresh'){notice('Checking local services…');return check()}
 if(cmd==='no')return deny()
 if(cmd==='yes'){
  const key=ticket;if(!key)return;ticket=null;$('#preview').innerHTML=''
  await api('approve',{id:key,text:input.value.trim()});input.value='';notice('Launch requested')
 }else if(cmd==='copy'){
  if(!voice.trim()||voice.length+input.value.length+1>4000)return notice('Check the transcript and draft length.')
  input.value+=(input.value?'\n':'')+voice;return go('Chat')
 }else if(['speak','listen','quiet'].includes(cmd)){
  stopped=false;await api(cmd);if(cmd!=='quiet'&&(page!=='Voice'||!document.hasFocus())){await api('quiet');return}recording=cmd==='listen'?'Recording requested…':cmd==='speak'?'Playback requested…':'';render()
 }else if(cmd==='sample')await api('sample',{action:id,id:extra||''})
 else if(t){
  if(['approve','resume','cancel'].includes(cmd)&&!confirm(cmd.toUpperCase()+' · '+t.name+'\n'+t.objective+'\n'+scope(t).replaceAll('<br>','\n')))return
  await api('task',{id:t.id,action:cmd,revision:t.revision,index:Number(id||0)})
 }
 await sync()
}
document.onclick=e=>{
 const b=e.target.closest('button')
 if(narrow.matches&&!document.body.classList.contains('fold')&&!e.target.closest('aside')){adapt();return}
 if(!b)return
 if(b.dataset.act)return act(b.dataset.act)
 if(b.id==='menu')document.body.classList.toggle('fold')
 if(b.id==='new')act('new')
 if(['settings','model'].includes(b.id))go('Settings')
 if(b.id==='mic')go('Voice')
 if(b.id==='scope')editor({kind:S.connection.room_provider==='nim'?'cloud_research':'research'})
 if(b.id==='send')send()
}
document.oninput=e=>{if(e.target===input)deny();if(e.target.id==='review')voice=e.target.value}
document.onchange=async e=>{if(e.target.id==='choose'){await api('select',{model:e.target.value});await sync();check()}}
document.onkeydown=e=>{
 if(dialog.open)return
 if(e.key==='Escape'){deny();if(page==='Voice')act('voice-stop');else if(S.jobs.includes('chat'))api('stop');if(narrow.matches)adapt()}
 if(e.ctrlKey&&e.key.toLowerCase()==='n'){e.preventDefault();act('new')}
 if(e.target===input&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}
}
dialog.onclose=()=>{
 if(cloudPreview){const {ticket}=cloudPreview;cloudPreview=null;api('discard_research',{ticket})}
 if(dialog.dataset.flow==='editor'&&dialog.dataset.kind==='plan')api('stopplan')
 $('#modal').replaceChildren()
}
window.onblur=()=>{if(recording||S?.voice_job)act('voice-stop');if(ticket)deny()}
window.onpagehide=()=>fetch('/quiet',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:'{}',keepalive:true})
async function boot(){
 await sync(true);check()
 async function poll(){
  try{await sync()}catch{notice('Local session ended. Reopen ANAKIN.');return}
  setTimeout(poll,S.jobs.length?140:450)
 }
 poll()
}
boot()
