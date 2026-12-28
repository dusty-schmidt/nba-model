// What /picks and /admin have in common: small words, the server's clock, and the update button.
const $=s=>document.querySelector(s),esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const STAT={pts:'points',reb:'rebounds',ast:'assists',fg3m:'threes'},ORDER=Object.keys(STAT);
const cap=s=>s[0].toUpperCase()+s.slice(1),odds=p=>p>0?'+'+p:'\u2212'+-p;
// The badge for a line that moved toward or away from a bet, with any text to go in it. The label is for screen readers.
const moveIcon=(way,text,label)=>'<span class="mv '+way+'"'+(label?' role="img" aria-label="'+esc(label)+'"':'')+'><svg viewBox="0 0 20 12" fill="currentColor" aria-hidden="true">'
  +(way==='toward'?'<path d="M0 0l7 6-7 6zM20 0l-7 6 7 6z"/><circle cx="10" cy="6" r="2.4"/>':'<path d="M6 0L0 6l6 6zM14 0l6 6-6 6z"/><circle cx="10" cy="6" r="2" fill="none" stroke="currentColor" stroke-width="1.4"/>')+'</svg>'+(text||'')+'</span>';
// The server's clock, so a phone set wrong still drops a game on time. The page sets skew.
let skew=0;
const now=()=>Date.now()+skew;

// The update button, in #ask and #got. It has its own state, so redrawing the rest of a page never touches it.
// UP.get says what it would cost ({night, tips, each, credits_left, has_key}); UP.done loads the page again afterwards.
const UP={get:()=>null,done:async()=>{}};
const U={step:'idle',night:'',since:0};
const day=n=>new Date(n+'T12:00').toLocaleDateString([],{weekday:'short',month:'short',day:'numeric'}),many=(n,w)=>n+' '+w+(n===1?'':'s');
function bill(){const u=UP.get(),games=u.tips.filter(t=>Date.parse(t)>now()).length;return{games,cost:games*u.each,left:u.credits_left,night:u.night}}
function whyNot(b){
  if(!UP.get().has_key)return 'No odds key is set, so lines cannot be updated.';
  if(!b.games)return 'No games left to start, so there is nothing to update.';
  if(b.left!==null&&b.left<b.cost)return 'Not enough credits: it needs up to '+b.cost+' and '+b.left+(b.left===1?' is':' are')+' left.';
  return ''}
function ask(){
  if(!UP.get())return;
  const b=bill(),no=whyNot(b),left=b.left===null?'':', '+b.left+' left';
  if(U.step==='sure'&&(no||U.night!==b.night))U.step='idle';
  const html=U.step==='busy'?'<div class="ask"><button disabled>Updating\u2026</button><span>Getting lines for '+many(U.games,'game')+', '+Math.round((Date.now()-U.since)/1000)+' s</span></div>'
    :U.step==='sure'?'<div class="ask"><span><b>Spend up to '+many(b.cost,'credit')+'?</b> '+(b.left===null?'':b.left+' left. ')+many(b.games,'game')+' on '+day(b.night)+'.</span><button class="yes" data-u="yes">Yes, update</button><button data-u="no">Cancel</button></div>'
    :'<div class="ask"><button data-u="ask"'+(no?' disabled':'')+'>Update all lines</button><span>'+(no||'<b>Up to '+many(b.cost,'credit')+left+'.</b> '+many(b.games,'game')+' on '+day(b.night)+'.')+'</span></div>';
  if(html!==ask.html)$('#ask').innerHTML=ask.html=html}
$('#ask').onclick=e=>{
  const b=e.target.closest('button'),what=b&&b.dataset.u;
  if(what==='ask'){Object.assign(U,{step:'sure',night:bill().night,since:Date.now()});ask();$('#ask .yes')?.focus()}
  else if(what==='no'){U.step='idle';ask();$('#ask button').focus()}
  else if(what==='yes'&&Date.now()-U.since>500)update()};  // not the second half of a double tap

$('#got').onclick=e=>{if(e.target.closest('[data-u=hide]')){$('#got').innerHTML='';$('#ask button').focus()}};

async function update(){
  if(U.step!=='sure')return;
  const night=U.night,tapped=now();
  Object.assign(U,{step:'busy',games:bill().games,since:Date.now()});$('#got').innerHTML='';ask();
  const clock=setInterval(ask,1000);
  let html;
  try{
    let a,d;
    try{a=await fetch('/api/bets/refresh?stat=pts&night='+night,{method:'POST'});d=await a.json()}catch(e){}
    if(!d||a.status===500)html='<p class="over">'+(d?'The update stopped part way: '+esc(d.error)+'.':'Lost contact during the update.')+' It may have used credits and saved some lines. Check the times above before trying again.</p>';
    else if(!a.ok)html='<p class="over">Not updated: '+esc(d.error)+'.</p>';
    else{
      html=(d.spent===0&&d.missing.length?'':'<p><b>Updated'+(d.spent===null?'':', '+many(d.spent,'credit')+' spent')+(d.credits_left===null?'':', '+d.credits_left+' left')+'.</b></p>')
        +d.missing.map(m=>'<p class="over">\u26a0 '+esc(m)+'.</p>').join('');
      try{const m=await fetch('/api/picks/moves?night='+night),v=await m.json();
        // An update another tab just made counts; an older one is not what this tap did.
        if(!m.ok)throw 0;if(v.at&&Date.parse(v.at)>tapped-180000)html+=moved(v)}
      catch(e){html+='<p class="dim">How the lines moved could not be loaded.</p>'}}
    await UP.done()}
  finally{clearInterval(clock);U.step='idle';$('#got').innerHTML=html?'<button class="hide" data-u="hide">Hide</button>'+html:'';ask()}}

// How lines moved against the value picks kept on first lines: the same measure the old dashboard uses.
function moved(v){
  const fresh=ORDER.filter(s=>v.new[s]).map(s=>v.new[s]+' '+STAT[s]),sum=c=>c.toward+c.away+c.same;
  const say=c=>'<b>'+c.toward+' toward the pick, '+c.away+' away</b>, '+c.same+' unchanged';
  const at=l=>l.line+' ('+odds(l.price)+')';
  // Picks from before our chance weighed DraftKings' price are a kind of their own.
  const who=v.method==='model alone'?'Picks of our model alone':'Our picks';
  let h=fresh.length?'<p>New lines: '+fresh.join(', ')+'.'+(sum(v.first)?'':' Movement shows from the next update.')+'</p>':'';
  if(sum(v.first)){
    h+=v.saved_between?'<p>'+who+' since their first saved line: '+say(v.first)+'.</p>'+(sum(v.last)?'<p>Since the last save before this update: '+say(v.last)+'.</p>':'')
      :'<p>'+who+' since their first saved line, which was also the last save: '+say(v.first)+'.</p>';}
  if(v.left_out)h+='<p>'+many(v.left_out,'pick')+' of our model alone, from earlier that day, '+(v.left_out===1?'is':'are')+' not counted.</p>';
  if(v.gone)h+='<p>'+many(v.gone,'pick')+' no longer '+(v.gone===1?'has':'have')+' a line.</p>';
  const rank={toward:0,away:1,same:2},list=[...v.picks].sort((a,b)=>rank[a.first]-rank[b.first]);
  if(list.length)h+='<details><summary>Show the '+many(list.length,'pick')+' that moved</summary><p class="dim">Toward means the market now leans more our way than when the pick was made.</p><ul>'+list.map(p=>'<li>'+esc(p.name)+' <span class="'+p.side+'">'+p.side+'</span> '+STAT[p.stat]+': first '+at(p.was)
    +(p.before&&(p.before.line!==p.was.line||p.before.price!==p.was.price)?', then '+at(p.before):'')+', now '+at(p.now)+'. <b>'+(p.first==='same'?'Back where it began':cap(p.first))+'</b></li>').join('')+'</ul></details>';
  return h}
