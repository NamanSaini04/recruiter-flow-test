'use client';
import {useState, useEffect} from 'react';
const api = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

async function request(path, token, body) {
  const response = await fetch(api + path, {method: body ? 'POST' : 'GET', cache: 'no-store',
    headers: {...(body && {'Content-Type':'application/json'}), ...(token && {Authorization:'Bearer '+token})},
    ...(body && {body:JSON.stringify(body)})});
  const result = await response.json();
  if (!response.ok) {
    const err = new Error(typeof result.detail === 'string' ? result.detail : 'Please check the form fields.');
    err.status = response.status;
    throw err;
  }
  return result;
}
function Input({label,name,type='text'}) {
  return <label>{label}<input name={name} type={type} required maxLength={type==='password'?1024:type==='email'?320:160}/></label>;
}
export default function Workspace() {
  const [token,setToken]=useState(''), [clients,setClients]=useState([]), [selected,select]=useState('');
  const [jobs,setJobs]=useState(null), [message,say]=useState(''), [busy,setBusy]=useState(false);
  function session(value) {
    sessionStorage.setItem('session',value); setToken(value); select(''); setClients([]); setJobs(null);
  }
  useEffect(()=>{setToken(sessionStorage.getItem('session') || '');},[]);
  function report(e) {
    if(e.status===401) session('');
    say(e.message);
  }
  useEffect(()=>{
    if(!token) return;
    let active=true;
    request('/clients',token).then(list=>{if(active){setClients(list); select(s=>s || list[0]?.id || '');}})
      .catch(e=>{if(active) report(e);});
    return ()=>{active=false;};
  },[token]);
  useEffect(()=>{
    let active=true;
    if(selected && token) request('/clients/'+selected+'/jobs',token)
      .then(list=>{if(active) setJobs(list);}).catch(e=>{if(active) report(e);});
    return ()=>{active=false;};
  },[token,selected]);
  async function submit(e,action) {
    e.preventDefault();
    const form=e.currentTarget, fields=Object.fromEntries(new FormData(form));
    setBusy(true); say('');
    try {
      if(action==='login') session((await request('/session',null,fields)).access_token);
      if(action==='client') {
        const item=await request('/clients',token,fields);
        setClients(list=>[...list,item]); setJobs(null); select(item.id); say('Client created.');
      }
      if(action==='job') {
        await request('/clients/'+selected+'/jobs',token,fields);
        setJobs(await request('/clients/'+selected+'/jobs',token)); say('Draft saved.');
      }
      form.reset();
    } catch(e) {report(e);} finally {setBusy(false);}
  }
  return <><header><b>AI by AI</b><span>Talent Platform</span>{token && <button disabled={busy} onClick={()=>{session('');say('');}}>Sign out</button>}</header><main>
    <h1>{token?'Client workspace':'Recruiter sign-in'}</h1><p role="status" aria-live="polite">{message}</p>
    {!token ? <form className="login" onSubmit={e=>submit(e,'login')}><Input name="email" label="Email" type="email"/><Input name="password" label="Password" type="password"/><button disabled={busy}>Sign in</button></form> :
    <div className="grid"><aside><h2>Clients</h2>{clients.map(c=><button key={c.id} disabled={busy} className={c.id===selected?'active':'client'} onClick={()=>{if(selected!==c.id){setJobs(null);select(c.id);say('');}}}>{c.name}</button>)}
    <form onSubmit={e=>submit(e,'client')}><Input name="name" label="New client name"/><button disabled={busy}>Add client</button></form></aside>
    <section><h2>{clients.find(c=>c.id===selected)?.name || 'Client requisitions'}</h2>
    {selected ? <><h3>Jobs</h3>{jobs===null?<p>Loading jobs…</p>:jobs.length===0?<p>No jobs yet.</p>:<ul>{jobs.map(j=><li key={j.id}><div><strong>{j.title}</strong><small>{j.location}</small></div><span>{j.status}</span></li>)}</ul>}
    <form onSubmit={e=>submit(e,'job')}><h3>Create requisition</h3><Input label="Role title" name="title"/><Input label="Location" name="location"/><button disabled={busy || jobs===null}>Save draft</button></form></>:<p>Add or select a client to see its jobs.</p>}</section></div>}
  </main></>;
}
