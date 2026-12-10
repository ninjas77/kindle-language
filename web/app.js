import { createClient } from '@supabase/supabase-js';
import { createEmptyCard, fsrs, Rating } from 'ts-fsrs';

const $ = s => document.querySelector(s);
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const config = window.KINDLE_CONFIG;
const configured = config?.supabaseUrl?.startsWith('https://') && !config.supabaseUrl.includes('YOUR-PROJECT') && config.supabasePublishableKey && !config.supabasePublishableKey.includes('YOUR-PUBLISHABLE');
const client = configured ? createClient(config.supabaseUrl, config.supabasePublishableKey) : null;
const scheduler = fsrs({ request_retention: 0.9, maximum_interval: 36500 });
let user = null, profile = null, state = {words:[],stats:{}}, current = null, revealed = false, guessResult = null, hintUsed = false, editId = null, authMode = 'login';
let selectedLanguage = localStorage.getItem('kindle-language-deck') || 'all';
const check = ({data,error}) => { if (error) throw Error(error.message); return data; };
const todayStart = () => { const d = new Date(); d.setHours(0,0,0,0); return d.toISOString(); };
const nextLocalMidnight = () => { const d = new Date(); d.setDate(d.getDate()+1); d.setHours(0,0,0,0); return d.toISOString(); };

async function allWords() {
  const result = [];
  for (let from=0;;from+=1000) {
    const page = check(await client.from('words').select('*').eq('user_id',user.id).order('created_at',{ascending:true}).range(from,from+999));
    result.push(...page);
    if (page.length < 1000) return result;
  }
}
async function deletedKindleIds() {
  const ids=new Set();
  for(let from=0;;from+=1000) {
    const page=check(await client.from('deleted_kindle_words').select('kindle_id').eq('user_id',user.id).range(from,from+999));
    page.forEach(row=>ids.add(row.kindle_id));
    if(page.length<1000)return ids;
  }
}
async function refresh() {
  if (!user || !profile) return;
  const words = await allWords();
  const {count,error} = await client.from('reviews').select('id',{count:'exact',head:true}).eq('user_id',user.id).gte('reviewed_at',todayStart());
  if (error) throw Error(error.message);
  const active = words.filter(w=>!w.retired&&!w.suspended);
  const ready = active.filter(w=>!w.skip_until||new Date(w.skip_until)<=new Date());
  state = { words, stats:{total:active.length, due:ready.filter(w=>w.repetitions>0 && new Date(w.due_at)<=new Date()).length, new:active.filter(w=>w.repetitions===0).length, learning:active.filter(w=>w.repetitions>0).length, reviewed_today:count||0} };
  renderStats(); renderDecks(); renderWords(); renderStudy();
}
function show(tab) { document.querySelectorAll('.view').forEach(v=>v.classList.toggle('hidden',v.id!==tab)); document.querySelectorAll('.nav button').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab)); if (tab==='study') renderStudy(); window.scrollTo({top:0,behavior:'smooth'}); }
function renderStats() { const s=state.stats; $('#hero-due').textContent=s.due; $('#stat-total').textContent=s.total; $('#stat-new').textContent=s.new; $('#stat-learning').textContent=s.learning; $('#stat-today').textContent=s.reviewed_today; $('#daily-target').value=profile.daily_target; $('#daily-target-label').textContent=profile.daily_target; }
function renderDecks() { document.querySelectorAll('[data-deck]').forEach(b=>b.classList.toggle('active',b.dataset.deck===selectedLanguage)); }
function queue() {
  const active=state.words.filter(w=>!w.retired&&!w.suspended&&(!w.skip_until||new Date(w.skip_until)<=new Date())&&(selectedLanguage==='all'||w.lang===selectedLanguage));
  const due=active.filter(w=>w.repetitions>0&&new Date(w.due_at)<=new Date()).sort((a,b)=>new Date(a.due_at)-new Date(b.due_at));
  const newWords=active.filter(w=>w.repetitions===0&&w.meaning).sort((a,b)=>new Date(a.created_at)-new Date(b.created_at));
  const remaining=Math.max(0,profile.daily_target-state.stats.reviewed_today);
  return [...due,...newWords].slice(0,remaining);
}
function masked(sentence,word,stem) {
  if (!sentence) return '';
  let result=escapeHtml(sentence);
  for (const term of [word,stem].filter(Boolean).sort((a,b)=>b.length-a.length)) {
    const safe=term.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    result=result.replace(new RegExp(`(^|[^\\p{L}\\p{N}])${safe}(?=$|[^\\p{L}\\p{N}])`,'giu'),'$1_______');
  }
  return result;
}
function collinsUrl(word) {
  return `https://www.collinsdictionary.com/dictionary/${word.lang==='es'?'spanish-english':'english'}/${encodeURIComponent(word.stem||word.word)}`;
}
function renderStudy() {
  if (!profile) return;
  const area=$('#study-area'),due=queue();
  const available=due.filter(w=>w.meaning);
  if (!available.length) {
    current=null;
    const missing=state.words.find(w=>!w.retired&&!w.suspended&&!w.meaning&&(selectedLanguage==='all'||w.lang===selectedLanguage));
    const atTarget=state.stats.reviewed_today>=profile.daily_target;
    area.innerHTML=`<div class="study-card empty"><div style="font-size:43px">✦</div><h3>${atTarget?'Daily target reached':missing?'Add meanings to start reviewing':'All caught up for now'}</h3><p>${atTarget?'Return tomorrow, or raise your daily target above.':missing?'Kindle does not include definitions. Find one for '+escapeHtml(missing.word)+' and confirm it.':'Import more words or return when a review is due.'}</p><button class="primary" ${missing?`data-edit="${missing.id}"`:`data-go="${state.words.length?'words':'import'}"`}>${missing?'Add a meaning':state.words.length?'Browse words':'Import words'}</button></div>`;
    $('#study-subtitle').textContent='Recall, check, and revisit.'; return;
  }
  if (!current||!available.some(w=>w.id===current.id)) {current=available[0];revealed=false;guessResult=null;hintUsed=false;}
  const w=current,question=masked(w.context,w.word,w.stem),hasContext=question.includes('_______');
  $('#study-subtitle').textContent=`${available.length} ready today · Recall first, then check.`;
  const failed=!guessResult?.correct;
  const actions=`<div class="buttonrow"><button class="secondary" data-skip="${w.id}">Skip today</button><button class="secondary" data-delete="${w.id}">Delete word</button></div>`;
  area.innerHTML=`<div class="study-card"><div class="study-top"><span>${hasContext?'Fill in the missing word':'Recall the word'}</span><span>${available.length} ready</span></div><p class="eyebrow" style="margin-top:30px">Meaning clue</p><p class="context">${escapeHtml(w.meaning)}</p>${revealed?`<a class="book" href="${collinsUrl(w)}" target="_blank" rel="noopener">Check Collins dictionary ↗</a>`:``}${hasContext?`<p class="context">“${question}”</p>`:''}<div class="book">${w.book?'From '+escapeHtml(w.book):'Your vocabulary'}</div><div class="study-bottom">${!revealed?`<input id="guess" class="text-input" placeholder="Type the word" autocomplete="off"><p id="hint-text" class="muted" style="font-size:13px">${hintUsed?'Starts with '+escapeHtml(hintPrefix(w.word))+'…':''}</p><div class="buttonrow"><button id="hint" class="secondary" ${hintUsed?'disabled':''}>Give me a hint</button><button id="reveal" class="primary">Check answer</button></div>${actions}`:`<div class="answer"><label>${guessResult===null?'Answer':guessResult.correct?'Correct':'Not quite'}</label><div>${escapeHtml(w.word)}</div></div><p class="muted" style="font-size:13px;margin:17px 0 0">${failed?'Not remembered. This will return sooner.':hintUsed?'Remembered with a hint. This counts as success.':'Remembered. This counts as success.'}</p><div class="buttonrow"><button class="primary" data-rating="${failed?'again':'good'}">Save and continue</button></div>${actions}`}</div></div>`;
  if (!revealed) $('#guess')?.focus();
}
function hintPrefix(word) {
  const letters=Array.from(word).filter(ch=>/\p{L}/u.test(ch));
  return letters.slice(0,Math.max(1,Math.ceil(letters.length*0.2))).join('');
}
function renderWords() {
  const query=$('#search').value.toLowerCase(),list=state.words.filter(w=>(selectedLanguage==='all'||w.lang===selectedLanguage)&&[w.word,w.stem,w.book,w.meaning].some(x=>(x||'').toLowerCase().includes(query)));
  $('#wordlist').innerHTML=list.length?list.map(w=>`<div class="word-row"><b>${escapeHtml(w.word)}<small class="language-tag">${w.lang==='es'?'ES':'EN'}</small></b><span>${escapeHtml(w.meaning||w.context||'Add a meaning')}</span><span><span class="pill ${new Date(w.due_at)<=new Date()&&!w.suspended&&!w.retired&&(!w.skip_until||new Date(w.skip_until)<=new Date())?'due':''}">${w.retired?'Done':w.suspended?'Paused':w.skip_until&&new Date(w.skip_until)>new Date()?'Skipped today':w.repetitions===0?'New':new Date(w.due_at)<=new Date()?'Due now':'Practicing'}</span></span><div class="word-actions"><button data-edit="${w.id}">Edit</button><button data-retire="${w.id}">${w.retired?'Restore':'Done'}</button><button data-delete="${w.id}">Delete</button></div></div>`).join(''):'<div class="empty"><h3>No matching words</h3></div>';
}
function message(text,error=false) {const el=$('#import-message');el.textContent=text;el.classList.remove('hidden');el.classList.toggle('error',error);}
const dictionaryCache = new Map();
async function dictionaryMeaning(word, stem, lang) {
  const terms=[stem,word].map(x=>String(x||'').trim()).filter((x,i,a)=>x&&a.indexOf(x)===i);
  for(const term of terms) {
    const key=`${lang}:${term.toLowerCase()}`;
    if(!dictionaryCache.has(key)) dictionaryCache.set(key,(async()=>{
      try {
        const response=await fetch(`https://en.wiktionary.org/api/rest_v1/page/definition/${encodeURIComponent(term)}`);
        if(!response.ok)return '';
        const entries=(await response.json())[lang]||[];
        const html=entries.flatMap(entry=>entry.definitions||[]).map(def=>def.definition).find(Boolean);
        if(!html)return '';
        const element=document.createElement('div');element.innerHTML=html;
        element.querySelectorAll('style,script').forEach(node=>node.remove());
        return element.textContent.trim().replace(/\s+/g,' ').slice(0,300);
      }catch{return '';}
    })());
    const meaning=await dictionaryCache.get(key);
    if(meaning)return meaning;
  }
  return '';
}
async function addDictionaryMeanings(items) {
  let next=0, checked=0, found=0;
  const workers=Array.from({length:4},async()=>{
    while(next<items.length) {
      const index=next++,item=items[index];
      item.meaning=await dictionaryMeaning(item.word,item.stem,item.lang);
      if(item.meaning)found++;
      checked++;
      if(checked%25===0||checked===items.length)message(`Finding definitions… ${checked}/${items.length} checked`);
    }
  });
  await Promise.all(workers);
  return found;
}
async function fillMissingMeanings() {
  const missing=state.words.filter(w=>!w.meaning);
  const notice=$('#word-message'),button=$('#fill-meanings');
  notice.classList.remove('hidden','error');
  if(!missing.length){notice.textContent='Every word already has a definition.';return;}
  button.disabled=true;
  let next=0,checked=0,found=0;
  try {
    await Promise.all(Array.from({length:4},async()=>{
      while(next<missing.length) {
        const word=missing[next++];
        const meaning=await dictionaryMeaning(word.word,word.stem,word.lang);
        if(meaning){check(await client.from('words').update({meaning}).eq('id',word.id).eq('user_id',user.id).eq('meaning',''));found++;}
        checked++;
        if(checked%25===0||checked===missing.length)notice.textContent=`Finding definitions… ${checked}/${missing.length} checked`;
      }
    }));
    notice.textContent=`Found ${found} definitions. ${missing.length-found} words still need a meaning.`;
    await refresh();
  }catch(error){notice.textContent=error.message;notice.classList.add('error');}
  finally{button.disabled=false;}
}
function kindleTime(value) {const n=Number(value);if(!Number.isFinite(n)||!n)return null;return new Date(n>1e11?n:n*1000).toISOString();}
async function parseKindle(file) {
  if(file.size>50*1024*1024)throw Error('File is too large (50 MB limit).');
  const bytes=new Uint8Array(await file.arrayBuffer());
  if(new TextDecoder().decode(bytes.slice(0,16))!=='SQLite format 3\0')throw Error('Choose a Kindle SQLite vocab.db file.');
  const SQL=await window.initSqlJs({locateFile:()=>new URL('./vendor/sql-wasm-browser.wasm',location.href).href});
  const db=new SQL.Database(bytes);
  try {
    const tables=new Set(db.exec("select name from sqlite_master where type='table'")[0]?.values.flat().map(x=>String(x).toUpperCase()));
    if(!tables.has('WORDS')||!tables.has('LOOKUPS'))throw Error('This database does not contain Kindle vocabulary tables.');
    const book=tables.has('BOOK_INFO');
    const result=db.exec(`select w.id,w.word,w.stem,w.lang,w.category,l.usage,l.timestamp,${book?'b.title':'null'} as book from WORDS w left join LOOKUPS l on l.rowid=(select l2.rowid from LOOKUPS l2 where l2.word_key=w.id order by l2.timestamp desc,l2.rowid desc limit 1) ${book?'left join BOOK_INFO b on b.id=l.book_key':''}`);
    return (result[0]?.values||[]).map(([id,word,stem,lang,category,context,time,book])=>({kindle_id:String(id),word:String(word||stem||'').trim(),stem:stem||'',lang:String(lang||'en').slice(0,2)==='es'?'es':'en',context:context||'',book:book||'',kindle_mastered:Number(category)===100,looked_up_at:kindleTime(time)})).filter(w=>w.word);
  } finally {db.close();}
}
async function upload(file) {
  if(!file)return;
  message('Reading and importing your Kindle vocabulary…');
  try {
    const parsed=await parseKindle(file), deleted=await deletedKindleIds(), items=parsed.filter(item=>!deleted.has(item.kindle_id)), existing=await allWords(), known=new Set(existing.map(w=>w.kindle_id));
    const existingMeanings=new Map(existing.filter(w=>w.kindle_id&&w.meaning).map(w=>[w.kindle_id,w.meaning]));
    for(const item of items)if(existingMeanings.has(item.kindle_id))item.meaning=existingMeanings.get(item.kindle_id);
    const unresolved=items.filter(item=>!item.meaning);
    await addDictionaryMeanings(unresolved);
    const found=items.filter(item=>item.meaning).length;
    for(let i=0;i<items.length;i+=100)check(await client.rpc('import_kindle_batch',{items:items.slice(i,i+100)}));
    const added=items.filter(item=>!known.has(item.kindle_id)).length;
    message(`Imported ${added} new words and refreshed ${items.length-added} existing words. Skipped ${parsed.length-items.length} words you deleted. Found definitions for ${found}/${items.length}. Review progress was kept.`);
    await refresh();
  } catch(e) {message(e.message,true);}
}
async function pairMac() {
  const notice=$('#pair-message');
  notice.classList.remove('hidden','error');
  notice.textContent='Connecting to the local sync helper…';
  try {
    const {data,error}=await client.auth.getSession();
    if(error||!data.session)throw Error('Sign in before connecting this Mac.');
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),8000);
    let response;
    try {response=await fetch('http://127.0.0.1:8765/pair',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({access_token:data.session.access_token,refresh_token:data.session.refresh_token}),signal:controller.signal
    });}finally{clearTimeout(timeout);}
    if(!response.ok)throw Error('The local sync helper could not verify this account.');
    notice.textContent='This Mac is connected. Sign in again in this browser to give it a separate session.';
  }catch(error){notice.textContent=error.name==='AbortError'||error.message==='Failed to fetch'?'Local connection did not complete. Use Download pairing file below.':error.message;notice.classList.add('error');}
}
async function downloadPairingFile() {
  const notice=$('#pair-message');notice.classList.remove('hidden','error');
  const {data,error}=await client.auth.getSession();
  if(error||!data.session){notice.textContent='Sign in before pairing this Mac.';notice.classList.add('error');return;}
  const payload={access_token:data.session.access_token,refresh_token:data.session.refresh_token};
  const url=URL.createObjectURL(new Blob([JSON.stringify(payload)],{type:'application/json'}));
  const link=document.createElement('a');link.href=url;link.download='kindle-language-pair.json';
  document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
  notice.textContent='Pairing file downloaded. Run python3 hosted_sync.py pair-file within five minutes, then sign in again in this browser.';
}
async function review(rating) {
  const w=current,grades={again:Rating.Again,good:Rating.Good};
  const card=w.fsrs_card?{...w.fsrs_card,due:new Date(w.fsrs_card.due),last_review:w.fsrs_card.last_review?new Date(w.fsrs_card.last_review):undefined}:createEmptyCard(new Date());
  const result=scheduler.next(card,new Date(),grades[rating]);
  const next={...result.card,due:result.card.due.toISOString(),last_review:result.card.last_review?.toISOString()||null};
  check(await client.from('words').update({fsrs_card:next,due_at:next.due,repetitions:w.repetitions+1,last_reviewed_at:new Date().toISOString()}).eq('id',w.id).eq('user_id',user.id));
  check(await client.from('reviews').insert({user_id:user.id,word_id:w.id,rating}));
  current=null;revealed=false;guessResult=null;hintUsed=false;await refresh();
}
async function skipWord(id) {
  check(await client.from('words').update({skip_until:nextLocalMidnight()}).eq('id',id).eq('user_id',user.id));
  current=null;revealed=false;guessResult=null;hintUsed=false;await refresh();
}
async function deleteWord(id) {
  const word=state.words.find(w=>w.id===id);
  if(!word||!confirm(`Permanently delete “${word.word}” and its review history?`))return;
  check(await client.rpc('delete_kindle_word',{word_id:id}));
  current=null;revealed=false;guessResult=null;hintUsed=false;await refresh();
}
async function findMeaning() {
  const word=$('#edit-word').value.trim(),lang=$('#edit-lang').value;if(!word)return;
  $('#find-meaning').textContent='Looking up…';
  try {
    const meaning=await dictionaryMeaning(word,word,lang);
    if(!meaning)throw Error('No definition found. Add your own meaning.');
    $('#edit-meaning').value=meaning;
  }catch(e){alert(e.message)}finally{$('#find-meaning').textContent='Find a definition';}
}
async function openWord(id) {
  editId=id||null;const w=state.words.find(x=>x.id===id);
  $('#modal-title').textContent=w?'Edit '+w.word:'Add a word';$('#word-form').reset();$('#edit-word').value=w?.word||'';$('#edit-word').disabled=!!w;$('#edit-lang').value=w?.lang|| (selectedLanguage==='es'?'es':'en');$('#edit-meaning').value=w?.meaning||'';$('#edit-context').value=w?.context||'';const collins=$('#collins-edit-link');collins.classList.toggle('hidden',!w);if(w)collins.href=collinsUrl(w);$('#modalback').classList.remove('hidden');
}
async function showApp(sessionUser) {
  user=sessionUser;
  if(!user){profile=null;$('#auth-view').classList.remove('hidden');$('#app-view').classList.add('hidden');$('#sign-out').classList.add('hidden');return;}
  profile=check(await client.from('profiles').select('*').eq('user_id',user.id).maybeSingle());
  if(!profile){const username=user.user_metadata?.username;if(!username)throw Error('Account username is missing.');profile=check(await client.from('profiles').insert({user_id:user.id,username}).select().single());}
  $('#account-label').textContent=profile.username;$('#auth-view').classList.add('hidden');$('#app-view').classList.remove('hidden');$('#sign-out').classList.remove('hidden');await refresh();
}
function authMessage(s){$('#auth-message').textContent=s;}
$('#auth-form').addEventListener('submit',async e=>{
  e.preventDefault();if(!client)return;
  const email=$('#auth-email').value.trim(),password=$('#auth-password').value,username=$('#auth-username').value.trim();
  try {
    if(authMode==='signup') {
      if(!/^[A-Za-z0-9_]{3,30}$/.test(username))throw Error('Username must be 3–30 letters, numbers, or underscores.');
      const {data,error}=await client.auth.signUp({email,password,options:{data:{username},emailRedirectTo:location.origin+location.pathname}});if(error)throw error;
      authMessage(data.session?'Account created. Loading your words…':'Check your email to confirm your account, then sign in.');
      if(data.session)await showApp(data.user);
    } else {const {data,error}=await client.auth.signInWithPassword({email,password});if(error)throw error;await showApp(data.user);}
  }catch(err){authMessage(err.message);}
});
document.querySelectorAll('[data-auth]').forEach(b=>b.addEventListener('click',()=>{authMode=b.dataset.auth;document.querySelectorAll('[data-auth]').forEach(x=>x.classList.toggle('active',x===b));$('#username-wrap').classList.toggle('hidden',authMode!=='signup');$('#auth-submit').textContent=authMode==='signup'?'Create account':'Sign in';authMessage('');}));
$('#reset-password').addEventListener('click',async()=>{if(!client)return;const email=$('#auth-email').value.trim();if(!email){authMessage('Enter your email first.');return;}const {error}=await client.auth.resetPasswordForEmail(email,{redirectTo:location.origin+location.pathname});authMessage(error?.message||'Check your email for a password reset link.');});
$('#sign-out').addEventListener('click',async()=>{await client.auth.signOut();await showApp(null);});
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;try{
  if(b.dataset.deck){selectedLanguage=b.dataset.deck;localStorage.setItem('kindle-language-deck',selectedLanguage);current=null;revealed=false;hintUsed=false;renderDecks();renderWords();renderStudy();}
  if(b.dataset.tab)show(b.dataset.tab);if(b.dataset.go)show(b.dataset.go);
  if(b.id==='hint'&&current&&!revealed){hintUsed=true;$('#hint-text').textContent=`Starts with ${hintPrefix(current.word)}…`;b.disabled=true;}
  if(b.id==='reveal'){const guess=$('#guess').value.trim();guessResult=guess?{guess,correct:guess.localeCompare(current.word,undefined,{sensitivity:'accent'})===0}:null;revealed=true;renderStudy();}if(b.dataset.rating)await review(b.dataset.rating);
  if(b.dataset.skip)await skipWord(b.dataset.skip);
  if(b.dataset.edit)await openWord(b.dataset.edit);
  if(b.dataset.retire){const w=state.words.find(x=>x.id===b.dataset.retire);check(await client.from('words').update({retired:!w.retired}).eq('id',w.id).eq('user_id',user.id));await refresh();}
  if(b.dataset.delete)await deleteWord(b.dataset.delete);
  if(b.id==='add-word')await openWord(null);if(b.id==='cancel-edit')$('#modalback').classList.add('hidden');if(b.id==='find-meaning')await findMeaning();if(b.id==='fill-meanings')await fillMissingMeanings();if(b.id==='pair-mac')await pairMac();if(b.id==='pair-file')await downloadPairingFile();
}catch(err){alert(err.message);}});
$('#word-form').addEventListener('submit',async e=>{e.preventDefault();const payload={word:$('#edit-word').value.trim(),lang:$('#edit-lang').value,meaning:$('#edit-meaning').value.trim(),context:$('#edit-context').value.trim()};try{if(editId)check(await client.from('words').update({lang:payload.lang,meaning:payload.meaning,context:payload.context}).eq('id',editId).eq('user_id',user.id));else check(await client.from('words').insert({user_id:user.id,...payload}));$('#modalback').classList.add('hidden');await refresh();}catch(err){alert(err.message);}});
$('#daily-target').addEventListener('change',async e=>{try{const daily_target=Number(e.target.value);profile=check(await client.from('profiles').update({daily_target}).eq('user_id',user.id).select().single());await refresh();}catch(err){alert(err.message);}});
$('#search').addEventListener('input',renderWords);$('#file').addEventListener('change',e=>upload(e.target.files[0]));const drop=$('#drop');drop.addEventListener('dragover',e=>{e.preventDefault();drop.classList.add('drag');});drop.addEventListener('dragleave',()=>drop.classList.remove('drag'));drop.addEventListener('drop',e=>{e.preventDefault();drop.classList.remove('drag');upload(e.dataTransfer.files[0]);});document.addEventListener('keydown',e=>{if(e.key==='Escape')$('#modalback').classList.add('hidden');if(e.key==='Enter'&&e.target.id==='guess')$('#reveal')?.click();});
if(!client)authMessage('This deployment needs a Supabase project URL and publishable key.');else{client.auth.onAuthStateChange((event,session)=>{if(event==='PASSWORD_RECOVERY'){const password=prompt('Enter a new password (at least 6 characters):');if(password)client.auth.updateUser({password}).then(({error})=>authMessage(error?.message||'Password updated.'));}if(session?.user && (!user||session.user.id!==user.id))showApp(session.user).catch(e=>authMessage(e.message));});client.auth.getUser().then(({data})=>showApp(data.user)).catch(e=>authMessage(e.message));}
