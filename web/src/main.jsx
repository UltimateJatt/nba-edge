import React,{useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import './styles.css'

const tabs=['Tonight','Parlays','Injuries','Players','Results']
const et=(x,date=false)=>x?new Date(x).toLocaleString('en-US',{timeZone:'America/New_York',timeStyle:'short',dateStyle:date?'short':undefined})+' ET':'Unknown time'
const odds=x=>x>0?'+'+x:x
const money=x=>(x<0?'-$':'$')+Math.abs(x).toFixed(2)
const shift=(x,n)=>new Date(Date.parse(x+'T12:00Z')+n*864e5).toISOString().slice(0,10)
const label=x=>new Date(x+'T12:00Z').toLocaleDateString('en-US',{timeZone:'UTC',weekday:'short',month:'short',day:'numeric'})
const pct=x=>x==null?'—':(x*100).toFixed(1)+'%'
const words=x=>x.replaceAll('_',' ').replace(/^(official|bdl) /,'now ')
const line=p=>p.side+' '+p.line+' '+p.market.replaceAll('_',' + ')
const notice="US FanDuel prices. Confirm in your FanDuel Ontario app."

async function api(path,body,method='POST'){
  let res
  try{
    res=await fetch('/api/'+path,body?{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
  }catch{throw Error('Connection lost. Check the server and try again.')}
  if(res.status===401 && path!=='login') window.dispatchEvent(new Event('locked'))
  const data=await res.json().catch(()=>({error:'Could not read response.'}))
  if(!res.ok||data.error) throw Error(data.error||'Could not load data.')
  return data
}

function useData(path,version){
  const [state,set]=useState({})
  useEffect(()=>{
    let active=true
    set(old=>old.path===path?old:{})
    if(path) api(path).then(data=>active&&set({data,path,loaded:Date.now()})).catch(e=>active&&set({error:e.message,path}))
    return ()=>{active=false}
  },[path,version])
  return path===state.path?state:{}
}

function Login({unlock}){
  const [error,set]=useState('')
  return <main><form onSubmit={async e=>{
    e.preventDefault()
    try{await api('login',{passcode:e.target.passcode.value}); unlock()}catch(e){set(e.message)}
  }}><h1>NBA Picks</h1><label>Passcode<input name="passcode" type="password" autoComplete="current-password" required/></label>
  <button>Sign in</button><p role="alert">{error}</p></form></main>
}

function Pick({p,open}){
  const need=p.side==='Over'?Math.floor(p.line+1)+'+':(Math.ceil(p.line)-1)+' or fewer'
  return <div className="pick">
    <div className="row"><button className="name" onClick={()=>open(p.player_id)}>{p.name}</button><strong>{odds(p.odds)}</strong></div>
    {line(p)} <small> · needs {need}</small>
    <div className="row"><progress aria-label="Estimated chance" value={p.chance} max="1"/>{pct(p.chance)}</div>
    {p.trend&&<div><small>Last {p.trend.games}: {p.side==='Over'?'over':'under'} {p.trend.hits} of {p.trend.games} (avg {p.trend.average})</small>
      {p.trend.label&&<span className={'trend '+p.trend.label}>{p.trend.label==='cold'?'Cold':'Hot'}</span>}</div>}
    <small>{p.cautions.map(x=>({no_spread:'Game spread unavailable',untested_market:'Limited testing',opponent_not_submitted:'Opponent report missing',below_price_bar:'Below the price bar (FanDuel cut over 5%)',cold_last_10:'Cold: chance lowered 1.5 points'}[x]||words(x))).join(' · ')}</small>
  </div>
}

function Tonight({data:d,open}){
  return <>
    {d.changes.some(c=>c.change!=='added')&&<article><h2>Since the last refresh</h2>{d.changes.map(({change,pick:p,reasons,previous},i)=>
      <p key={i}><b>{{added:'New',dropped:'Dropped',price_moved:'Price moved'}[change]}: </b>{p.name} · {line(p)} {previous&&odds(previous)+' → '}{odds(p.odds)} {reasons?.map(words).join(', ')}</p>)}</article>}
    {!d.games.length&&<p>No games saved for this date.</p>}
    {d.games.map(g=>{
      const picks=d.picks.filter(p=>p.game===g.game)
      return <article key={g.game} className={g.available?'':'dim'}>
        <small>{et(g.tip)} · {g.postponed?'Postponed':g.started?'Started':picks.length+(picks.length===1?' pick':' picks')}</small>
        <h2>{g.matchup}</h2>
        {picks.length?picks.map(p=><Pick key={p.player_id} p={p} open={open}/>):<p>{g.reason}</p>}
      </article>
    })}
  </>
}

function Quote({ticket:t,args,open,logged}){
  const [result,set]=useState(null),[error,fail]=useState(''),[busy,wait]=useState(false)
  const [quote,change]=useState('')
  const terms={...args,game:t.legs[0].game,quote:Number(quote)}
  async function submit(e){
    e.preventDefault()
    wait(true);fail('')
    try{
      if(result){
        const saved=await api('bets',{...terms,stake:Number(e.target.stake.value)})
        set(null);change('')
        logged(saved.warning||'Recorded in Results.')
      }else{
        const {options}=await api('boost',terms)
        if(!options.length) throw Error('No match. Refresh and check the legs.')
        set(options[0])
      }
    }catch(e){fail(e.message)}finally{wait(false)}
  }
  return <article><small>{et(t.legs[0].tip)}</small><h2>{t.legs[0].matchup}</h2>
    {t.legs.map(p=><Pick key={p.player_id} p={p} open={open}/>)}
    <p>Lowest quote that's worth it <strong>{odds(t.lowest)}</strong></p>
    <form onSubmit={submit}>
      <label>FanDuel quote before boost<input required placeholder="+280" pattern="[+\-]?[0-9]+" value={quote} onChange={e=>{change(e.target.value);set(null);fail('')}}/></label>
      {result?<><h2 className={result.stake?'green':'red'}>{result.stake?'GOOD':'SKIP'}</h2>
        <p>{result.reason||(result.stake?'Quote meets the target. Suggested stake '+money(result.stake):'Quote below the target. No suggested stake.')}</p>
        <label>Actual stake ($)<input required type="number" name="stake" min=".01" step=".01" defaultValue={result.stake||''}/></label>
        <button disabled={busy}>{result.stake?'I placed this bet':'I placed it anyway'}</button></>:<button disabled={busy}>Check quote</button>}
      <p role="alert">{busy?'Checking…':error}</p>
    </form>
  </article>
}

function Parlays({data:d,open,reload,expired}){
  const [list,set]=useState(null),[error,fail]=useState(''),[busy,wait]=useState(false)
  const top=useRef()
  useEffect(()=>{top.current?.scrollIntoView();top.current?.focus()},[list])
  async function calculate(e){
    e.preventDefault()
    const args={run_id:d.run_id}
    for(const [k,v] of new FormData(e.target)) if(v!=='') args[k]=Number(v)
    set(null);fail('');wait(true)
    try{set({args,...await api('boost',args)})}catch(e){fail(e.message)}finally{wait(false)}
  }
  return <>
    <article><h2>Profit boost</h2><p>{money(d.spent)} logged · $20 nightly limit</p>
      <form onSubmit={calculate} onChange={()=>set(null)}>
        <fieldset disabled={busy}>
          <label>Boost (%)<input name="percent" type="number" min=".01" step=".01" required/></label>
          <label>Minimum legs<input name="min_legs" type="number" min="3" max="6" defaultValue="3" required/></label>
          <label>Minimum odds<input name="min_odds" placeholder="Optional, +200" pattern="[+\-]?[0-9]+"/></label>
          <label>Maximum bet ($)<input name="max_bet" type="number" min=".01" step=".01" defaultValue="6" required/></label>
          <label>Game<select name="game"><option value="">All upcoming games</option>{d.games.filter(g=>g.available).map(g=><option key={g.game} value={g.game}>{g.matchup}</option>)}</select></label>
          <button disabled={!d.run_id||expired}>Rank games</button>
        </fieldset>
      </form>
      <p role="alert">{busy?'Checking…':error||(!d.run_id?'Refresh on Tonight first.':list&&!list.options.length?'No games meet these terms.':'')}</p>
    </article>
    {!expired&&!!list?.options.length&&<h2 ref={top} tabIndex="-1">Best games for this boost</h2>}
    {!expired&&list?.options.map(t=><Quote key={t.legs[0].game} ticket={t} args={list.args} open={open} logged={reload}/>)}
    <h2>Tracking only, don't bet</h2>
    {['3-leg','4-leg','5-leg','lotto'].map(k=>{
      const t=d.parlays.find(x=>x.kind===k)
      return <article key={k}><h3>{k}</h3>{t?<><p>{money(t.stake)} pretend stake · {odds(t.odds)} {t.cautions.length?' · Below +1000 target':''}</p>
        {t.legs.map(p=><Pick key={p.game} p={p} open={open}/>)}</>:<p>No distinct ticket available.</p>}</article>
    })}
  </>
}

const severity=['Out','Doubtful','Questionable','Day-To-Day','Probable','Available']
// One row per player: the official report first, BallDontLie only where it adds or disagrees.
function merge(entries){
  const rows=[],seen={}
  for(const x of entries){
    if(x.source==='NBA'||x.id==null||!seen[x.id]){
      const [last,first]=x.name.split(', ')
      const row={...x,name:first?first+' '+last:x.name}
      rows.push(row)
      if(x.id!=null)seen[x.id]=row
    }else if(seen[x.id].status!==x.status)seen[x.id].other=x.status
  }
  const order=x=>severity.indexOf(x.status)+1||9
  return rows.sort((a,b)=>a.team.localeCompare(b.team)||order(a)-order(b)||a.name.localeCompare(b.name))
}

function Injuries({data:d}){
  const [q,set]=useState('')
  return <><p>Official report · {et(d.report,true)}</p>
    {(!d.report||Date.now()-Date.parse(d.report)>5400000)&&<p className="warn">Report missing or old. Refresh on Tonight.</p>}
    <label>Filter injuries<input type="search" value={q} onChange={e=>set(e.target.value.toLowerCase())}/></label>
    {!d.games.length&&<p>No games saved.</p>}
    {d.games.map(g=><article key={g.game}><h2>{g.matchup}</h2>
      {g.missing.length>0&&<p className="warn">No submission found · {g.missing.join(', ')}</p>}
      {merge(g.entries).filter(x=>[x.team,x.name,x.status].join(' ').toLowerCase().includes(q)).map((x,i)=>
        <div key={i} className="pick"><small>{x.team}{x.source!=='NBA'&&' · BallDontLie only'}</small>
          <p>{x.name} · <b className={x.status==='Out'?'red':/Available|Probable/.test(x.status)?'green':'warn'}>{x.status}</b>{x.other&&<span className="warn"> · BallDontLie says {x.other}</span>}</p><small className="clamp">{x.reason}</small></div>)}
      <p className="empty">No matching entries.</p>
    </article>)}</>
}

function Players({open,version}){
  const [q,set]=useState('')
  const {data,error,loaded}=useData(q&&'players?q='+encodeURIComponent(q),version)
  return <article><label>Find a player<input type="search" maxLength="80" onChange={e=>set(e.target.value.trim())}/></label>
    {loaded&&Date.now()-loaded>1200000&&<p>Search again for newer information.</p>}
    {q&&!data&&<p>{error||'Searching…'}</p>}
    {data?.players.map(([id,name])=><button className="name" key={id} onClick={()=>open(id)}>{name}</button>)}
    {data&&!data.players.length&&<p>No players found.</p>}
  </article>
}

function Panel({id,close,version}){
  const ref=useRef()
  useEffect(()=>{ref.current.showModal()},[])
  const {data:d,error}=useData('players/'+id,version)
  const [stale,setStale]=useState(false)
  useEffect(()=>{const timer=setTimeout(()=>setStale(true),60000);return ()=>clearTimeout(timer)},[])
  return <dialog ref={ref} onClose={close} aria-label="Player details">
    <button onClick={()=>ref.current.close()}>Close</button><small> Estimates are unproven.</small>
    {!d?<p>{error||'Loading…'}</p>:<>
      <h2>{d.name}</h2><p>{d.status.map(x=>x.source+' · '+x.status).join(', ')||'No injury entry found for tonight.'}</p>
      <h3>Last 10 played</h3>
      {d.games.length?<div className="table"><table><thead><tr>{['Date','PTS','REB','AST','PRA','MIN'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{[...d.games,[d.season+' avg',...d.avg]].map((r,i)=><tr key={i}>{r.map((x,j)=><td key={j}>{x??'—'}</td>)}</tr>)}</tbody></table></div>:<p>No games saved.</p>}
      <h3>Tonight · Other books’ view</h3><p>These chances aren’t player projections.</p><small>{notice}</small>
      {stale&&<p className="warn">Reopen to check for fresh lines.</p>}
      {!stale&&d.lines.map((p,i)=><p key={i}>{line(p)} · {odds(p.odds)} · {pct(p.chance)}</p>)}
      {!d.lines.length&&<p>No recent lines. Refresh on Tonight.</p>}
    </>}
  </dialog>
}

function Record({x}){
  if(!x.n&&!x.staked)return <p>Nothing settled yet{x.pending>0&&' · '+money(x.pending)+' pending'}</p>
  return <><p>{x.wins} won · {x.losses} lost{x.few&&' · too few to judge'}</p>
    <p>Settled stakes {money(x.staked)} · Returned {money(x.returned)}</p>
    <strong>Profit {money(x.profit)}</strong> · Pending {money(x.pending)}</>
}

function Results({data:d,reload}){
  const [error,set]=useState('')
  return <>
    <article><h2>Real money</h2><Record x={d.real}/>
      {!d.bets.length&&<p>No bets logged.</p>}
      {d.bets.map(b=><div key={b.id} className="pick">
        <p>{b.date} · {money(b.stake)} at {odds(b.odds)} · {b.detail.percent}% boost · {b.result||'Pending'}</p>
        {b.detail.legs.map(p=><p key={p.player_id}>{p.name} · {line(p)}</p>)}
        <button onClick={async()=>{if(confirm('Remove this bet from results?'))try{await api('bets/'+b.id,{},'DELETE');reload('Bet removed.')}catch(e){set(e.message)}}}>Remove</button>
      </div>)}<p role="alert">{error}</p>
    </article>
    <article><h2>Paper · Tracking only, don't bet</h2>
      {Object.entries(d.paper).map(([k,x])=><div key={k} className="pick"><h3>{k}</h3><Record x={x}/></div>)}
      {!Object.keys(d.paper).length&&<p>No paper tickets yet.</p>}
    </article>
    <article><h2>Pick accuracy</h2><p>{d.picks.n} settled picks{d.picks.few&&' · too few to judge'}</p>
      Hit rate {pct(d.picks.hit)} · Average predicted {pct(d.picks.chance)}</article>
  </>
}

function App(){
  const [tab,go]=useState(0),[day,date]=useState(''),[id,open]=useState(null)
  const [locked,lock]=useState(false),[version,update]=useState(0),[msg,say]=useState('')
  const [job,setJob]=useState({}),[time,tick]=useState(Date.now)
  const path=['slate','slate','injuries','','results'][tab]+(day&&(tab===0||tab===2)?'?date='+day:'')
  const {data:d,error,loaded}=useData(!locked&&path,version)
  function reload(text=''){say(text);update(x=>x+1)}
  useEffect(()=>{
    const logout=()=>lock(true)
    window.addEventListener('locked',logout)
    const timer=setInterval(()=>tick(Date.now()),1000)
    return ()=>{clearInterval(timer);window.removeEventListener('locked',logout)}
  },[])
  useEffect(()=>{
    if(locked)return
    let live=true,timer
    async function poll(){
      try{
        const next=await api('refresh')
        if(!live)return
        setJob(next)
        if(next.state==='running')timer=setTimeout(poll,1200)
        else if(job.state==='running')reload()
      }catch(e){if(live){say(e.message);timer=setTimeout(poll,5000)}}
    }
    poll()
    return ()=>{live=false;clearTimeout(timer)}
  },[locked,job.state])
  async function start(){
    say('')
    try{setJob(await api(tab===4?'results':'refresh',{}))}catch(e){say(e.message)}
  }
  const age=d?.age==null?null:d.age+Math.max(0,time-loaded)/60000
  const expired=age>20||Boolean(d?.today&&d.today!==new Date(time).toLocaleDateString("sv-SE",{timeZone:"America/New_York"}))
  useEffect(()=>{
    const tips=(d?.games||[]).filter(g=>g.available).map(g=>Date.parse(g.tip))
    if(!tips.length)return
    const timer=setTimeout(()=>update(v=>v+1),Math.min(2**31-1,Math.max(30000,Math.min(...tips)-Date.now()+2000)))
    return ()=>clearTimeout(timer)
  },[d])
  if(locked)return <Login unlock={()=>{lock(false);reload()}}/>
  const View=[Tonight,Parlays,Injuries,Players,Results][tab]
  return <main>
    <header><h1>NBA <span>Picks</span></h1><nav>{tabs.map((x,i)=><button key={x} aria-current={tab===i?'page':undefined} onClick={()=>{go(i);say('')}}>{x}</button>)}</nav></header>
    <h2>{tabs[tab]}</h2><small>All estimates are unproven. Times in ET.</small>
    {tab!==2&&<p>{notice}</p>}
    {(tab===0||tab===2)&&d&&<div className="dates">
      <button aria-label="Previous day" onClick={()=>date(shift(d.date,-1))}>←</button><strong>{label(d.date)}</strong>
      <button aria-label="Next day" onClick={()=>date(shift(d.date,1))}>→</button>{day&&<button onClick={()=>date('')}>Today</button>}</div>}
    {tab<2&&d&&<p>{age==null?'No saved qualifying prices':'Oldest price '+Math.floor(age)+' min old'}</p>}
    {expired&&<p className="warn">Prices or game times need updating. Refresh on Tonight.</p>}
    {(tab===4||tab===0&&d&&d.date===d.today)&&<button disabled={job.state==='running'} onClick={start}>{tab===4?'Update results':'Refresh · about '+d.credits+' credits'}</button>}
    <div aria-live="polite"><p>{job.message} {job.finished&&'Last finished '+et(job.finished,true)} {job.credits!=null&&' · '+job.credits+' credits left'}</p><strong>{msg}</strong></div>
    {loaded&&time-loaded>1200000&&<p className="warn">This page may be out of date. <button onClick={()=>reload()}>Reload saved data</button></p>}
    {error?<p role="alert">{error} <button onClick={()=>reload()}>Retry</button></p>:d||tab===3?
      <View key={path+(d?.run_id||'')} data={d} open={open} reload={reload} expired={expired} version={version}/>:<p>Loading…</p>}
    {id!==null&&<Panel id={id} close={()=>open(null)} version={version}/>}
  </main>
}
createRoot(document.getElementById('root')).render(<App/>)
