'use strict';
const $ = id => document.getElementById(id);
const state = {user:null,reports:[],categories:[],kind:'',tab:'browse'};
const icons={Electronics:'◉',Accessories:'◇',Documents:'▤',Bags:'▣',Keys:'⚿',Other:'◎'};
function el(tag, text, cls) {
  const n=document.createElement(tag);
  if(text!==undefined)n.textContent=text;
  if(cls)n.className=cls;
  return n;
}
function button(text, handler, cls='outline'){
  const b=el('button',text,cls);b.type='button';b.addEventListener('click',handler);return b;
}
async function api(path, data) {
  const options=data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)};
  const r=await fetch('/api'+path,options); const result=await r.json();
  if(!r.ok)throw Error(result.error||'Request failed.');return result;
}
function notice(text='',error=false){$('notice').textContent=text;$('notice').className=error?'error':'';}
async function refresh(){
  const [session,data]=await Promise.all([api('/session'),api('/reports')]);
  state.user=session.user;state.reports=data.reports;state.categories=data.categories;
  $('username').textContent=state.user?.username||'';
  $('auth-button').textContent=state.user?'Sign out':'Sign in';
  const select=$('category'), current=select.value;
  select.replaceChildren(new Option('All categories',''),...state.categories.map(c=>new Option(c,c)));
  select.value=current;
  $('lost-count').textContent=state.reports.filter(r=>r.kind==='lost'&&r.status==='open').length;
  $('found-count').textContent=state.reports.filter(r=>r.kind==='found'&&r.status==='open').length;
  $('resolved-count').textContent=state.reports.filter(r=>r.status==='resolved').length;
  render();if(state.tab==='workspace')await workspace();
}
function reportCard(r) {
  const c=el('article',undefined,'item'),top=el('div',undefined,'item-top');
  top.append(el('span',icons[r.category]||icons.Other,'category-icon'),el('span',r.status==='resolved'?'Resolved':r.kind,'tag '+(r.status==='resolved'?'resolved':r.kind)));
  c.append(top,el('h3',r.title),el('p',r.description));
  const d=el('div',undefined,'details');
  d.append(el('span',r.category+' · '+r.location),el('span',r.event_date+(r.owner_id===null?' · Sample report':'')));
  c.append(d);
  const actions=el('div',undefined,'buttons');
  if(r.status==='open'){
    actions.append(button('Find matches',()=>showMatches(r)));
    if(r.owner_id===state.user?.id)actions.append(button('Mark resolved',()=>confirmClose(r)));
    else if(r.kind==='found'&&r.owner_id!==null)actions.append(button('Claim item',()=>claim(r),'primary'));
  }
  c.append(actions);return c;
}
function render(){
  const q=$('search').value.trim().toLowerCase(), cat=$('category').value;
  const filtered=state.reports.filter(r=>(!state.kind||r.kind===state.kind)&&(!cat||r.category===cat)&&[r.title,r.description,r.location].some(s=>s.toLowerCase().includes(q)));
  $('item-count').textContent=filtered.length+' report'+(filtered.length===1?'':'s');
  $('cards').replaceChildren(...(filtered.length?filtered.map(reportCard):[el('div','No matching reports. Try clearing a filter.','empty')]));
}
function modal(title,content){
  $('dialog-title').textContent=title;$('dialog-body').replaceChildren(content);$('dialog-error').textContent='';
  if(!$('dialog').open)$('dialog').showModal();
}
function fail(error){$('dialog-error').textContent=error.message;}
function field(form,label,name,opts={}){
  const wrap=el('label',label),input=opts.options?el('select'):el(opts.multiline?'textarea':'input');
  input.name=name;input.required=true;
  if(opts.options)input.append(...opts.options.map(v=>new Option(v,v)));
  else if(!opts.multiline)input.type=opts.type||'text';
  if(opts.max)input.maxLength=opts.max;
  if(opts.min)input.minLength=opts.min;
  if(opts.value)input.value=opts.value;
  if(opts.placeholder)input.placeholder=opts.placeholder;
  wrap.append(input);if(opts.hint)wrap.append(el('small',opts.hint));form.append(wrap);return input;
}
function formSubmit(form, label, action){
  const b=el('button',label,'primary');b.type='submit';form.append(b);form.addEventListener('submit',async e=>{
    e.preventDefault();b.disabled=true;$('dialog-error').textContent='';
    try{await action(Object.fromEntries(new FormData(form)));}catch(err){fail(err);}finally{b.disabled=false;}
  });
}
function auth(register=false,after=null){
  const f=el('form');
  field(f,'Username','username',{min:3,max:24});
  field(f,'Password','password',{type:'password',min:10,max:128,hint:'Use a unique password with at least 10 characters.'});
  formSubmit(f,register?'Create account':'Sign in',async data=>{
    if(register)await api('/register',data);
    await api('/login',data);$('dialog').close();await refresh();notice('Signed in successfully.');if(after)after();
  });
  f.append(button(register?'Already have an account? Sign in':'New to FindBack? Create account',()=>auth(!register,after)));
  modal(register?'Create your account':'Sign in',f);
}
function requireAuth(after){if(!state.user){auth(false,after);return false;}return true;}
function report(){
  if(!requireAuth(report))return;
  const f=el('form');
  field(f,'Report type','kind',{options:['lost','found']});
  field(f,'Item name','title',{min:3,max:80,placeholder:'e.g. Blue backpack'});
  field(f,'Category','category',{options:state.categories});
  field(f,'Public description','description',{multiline:true,min:10,max:500,hint:'Avoid names, ID numbers, serial numbers or private identifying details.'});
  field(f,'General campus location','location',{min:2,max:80});
  const today=new Date();const localDate=new Date(today.getTime()-today.getTimezoneOffset()*60000).toISOString().slice(0,10);
  const dateInput=field(f,'Date lost or found','event_date',{type:'date',value:localDate});dateInput.max=localDate;
  formSubmit(f,'Publish report',async data=>{
    const result=await api('/reports',data);$('dialog').close();await refresh();notice('Report published. Check possible matches.');const r=state.reports.find(r=>r.id===result.id);if(r)showMatches(r);
  });
  modal('Report an item',f);
}
async function showMatches(r){
  const container=el('div');container.append(el('p','Potential matches for '+r.title+'. Scores are heuristic similarity, not proof of ownership.','muted'));
  modal('Possible matches',container);
  try{
    const data=await api('/reports/'+r.id+'/matches');
    if(!data.matches.length)container.append(el('div','No candidate matches yet. Check back later.','empty'));
    for(const m of data.matches){
      const card=el('article',undefined,'match');card.append(el('strong',m.item.title),el('p',m.item.location+' · '+m.item.event_date),el('p',m.item.description),el('div',m.score+' / 100 similarity','score'));
      const meter=el('progress');meter.max=100;meter.value=m.score;meter.setAttribute('aria-label','Similarity score');card.append(meter,el('p',m.reasons.join(' · '),'muted'));
      if(m.item.kind==='found'&&m.item.owner_id!==null&&m.item.owner_id!==state.user?.id)card.append(button('Submit claim',()=>claim(m.item),'primary'));
      container.append(card);
    }
  }catch(err){fail(err);}
}
function claim(r){
  if(!requireAuth(()=>claim(r)))return;
  const f=el('form');f.append(el('p','Explain one distinguishing feature of '+r.title+' that was not made public. Your proof is visible only to you and the report owner.','muted'));
  field(f,'Ownership evidence','proof',{multiline:true,min:10,max:500,hint:'Do not submit any government IDs, passwords, addresses or financial details.'});
  formSubmit(f,'Send claim',async data=>{await api('/reports/'+r.id+'/claim',data);$('dialog').close();notice('Claim submitted for the finder to review.');await refresh();});
  modal('Claim found item',f);
}
function confirmClose(r){
  const d=el('div');d.append(el('p','Mark '+r.title+' as resolved? Any pending claims will be rejected.'));
  d.append(button('Mark resolved',async()=>{try{await api('/reports/'+r.id+'/close',{});$('dialog').close();await refresh();notice('Report resolved.');}catch(err){fail(err);}},'primary'));
  modal('Resolve report',d);
}
function changeTab(tab){
  state.tab=tab;for(const id of ['browse','workspace'])$(id).classList.toggle('hidden',id!==tab);
  document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab));
  if(tab==='workspace')workspace().catch(err=>notice(err.message,true));
}
async function workspace(){
  $('claims').replaceChildren();$('my-reports').replaceChildren();
  if(!state.user){const d=el('div','Sign in to see your own reports and claims.','empty');d.append(document.createElement('br'),button('Sign in',()=>auth()));$('my-reports').append(d);return;}
  const reports=state.reports.filter(r=>r.owner_id===state.user.id),grid=el('div',undefined,'cards');
  grid.append(...(reports.length?reports.map(reportCard):[el('p','You have no reports yet.','empty')]));$('my-reports').append(grid);
  const {claims}=await api('/claims');
  if(!claims.length){$('claims').append(el('p','No claims to show.','empty'));return;}
  for(const c of claims){
    const card=el('article',undefined,'claim');card.append(el('strong',c.title),el('p',(c.owner_id===state.user.id?'From '+c.username:'Your claim')+' · '+c.status),el('p',c.proof));
    if(c.status==='pending'&&c.owner_id===state.user.id){
      const actions=el('div',undefined,'buttons');
      for(const decision of ['approved','rejected'])actions.append(button(decision==='approved'?'Approve':'Reject',()=>decide(c,decision),decision==='approved'?'primary':'outline'));
      card.append(actions);
    }$('claims').append(card);
  }
}
function decide(c,decision){
  const d=el('div');d.append(el('p',decision==='approved'?'Approve this claim and resolve the report? All other pending claims will be rejected.':'Reject this claim?'));
  d.append(button('Confirm',async()=>{try{await api('/claims/'+c.id+'/decision',{decision});$('dialog').close();await refresh();notice('Claim '+decision+'.');}catch(err){fail(err);}},'primary'));
  modal('Review claim',d);
}
$('dialog-close').addEventListener('click',()=>$('dialog').close());
$('search').addEventListener('input',render);$('category').addEventListener('change',render);
document.querySelectorAll('[data-kind]').forEach(b=>b.addEventListener('click',()=>{state.kind=b.dataset.kind;document.querySelectorAll('[data-kind]').forEach(x=>x.classList.toggle('selected',x===b));render();}));
document.querySelectorAll('[data-tab]').forEach(b=>b.addEventListener('click',()=>changeTab(b.dataset.tab)));
$('report-button').addEventListener('click',report);$('hero-report').addEventListener('click',report);
$('auth-button').addEventListener('click',async()=>{try{if(!state.user){auth();return;}await api('/logout',{});await refresh();notice('Signed out.');}catch(e){notice(e.message,true);}});
refresh().catch(e=>notice('Unable to load the dashboard: '+e.message,true));
