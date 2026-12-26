"use client";

import { useEffect, useRef, useState } from "react";
import { JOURNEY_SECTIONS, recruitmentJourneyStore } from "./recruitmentJourney";

export function RecruitmentJourneyNav({job, token, disabled}) {
  const scope=`${job.owner_id}:${job.client_id}:${job.id}:${token}`;
  const identity=useRef({scope}); if(identity.current.scope!==scope)identity.current={scope};
  const current=identity.current, store=useRef(null), pending=useRef(null);
  const [saved,setSaved]=useState({scope:current,section:null,unavailable:false});
  const visible=saved.scope===current?saved:{section:null,unavailable:false};
  useEffect(()=>{
    let cancelled=false;store.current=null;if(pending.current?.scope!==current)pending.current=null;setSaved({scope:current,section:null,unavailable:false});
    recruitmentJourneyStore({ownerId:job.owner_id,clientId:job.client_id,jobId:job.id}).then(value=>{
      let section=value.read(); if(cancelled||identity.current!==current)return;
      if(pending.current?.scope===current){section=pending.current.section;value.write(section);pending.current=null;}
      store.current={scope:current,value};setSaved({scope:current,section,unavailable:false});
    }).catch(()=>{if(!cancelled&&identity.current===current)setSaved({scope:current,section:null,unavailable:true});});
    return()=>{cancelled=true;store.current=null;};
  },[current,job.owner_id,job.client_id,job.id]);
  function go(section) {
    if(disabled||!JOURNEY_SECTIONS.some(([key])=>key===section))return;
    const jobDetails=document.getElementById(`requisition-details-${job.id}`);
    const target=section==="requisition"?jobDetails?.querySelector("summary"):jobDetails?.querySelector(`[data-journey-target="${section}"]`);
    if(!target){setSaved(old=>old.scope===current?{...old,missing:true}:{scope:current,section:null,unavailable:false,missing:true});return;}
    target.focus({preventScroll:true});target.scrollIntoView({block:"start"});
    const scopedStore=store.current?.scope===current?store.current.value:null;
    try {if(scopedStore)scopedStore.write(section);else if(!visible.unavailable)pending.current={scope:current,section};setSaved({scope:current,section:scopedStore?section:null,unavailable:!scopedStore&&Boolean(visible.unavailable),missing:false});}
    catch {setSaved({scope:current,section:null,unavailable:true});}
  }
  const label=JOURNEY_SECTIONS.find(([key])=>key===visible.section)?.[1];
  return <nav aria-label="Recruitment journey" className="recruitment-journey" tabIndex={-1}>
    <h4>Recruitment journey</h4>
    <p>Move between sections without leaving this job. Candidate lists and saved drafts must be loaded again after a refresh; unsaved edits and selections are not restored.</p>
    <div className="recruitment-journey-buttons">{JOURNEY_SECTIONS.map(([key,name])=><button key={key} type="button" disabled={disabled} onClick={()=>go(key)}>Go to {name}</button>)}</div>
    {label&&<p><button type="button" disabled={disabled} onClick={()=>go(visible.section)}>Resume {label}</button> <span>Last section in this browser tab.</span></p>}
    {visible.unavailable&&<p role="status">Section recovery is unavailable. Navigation still works.</p>}
    {visible.missing&&<p role="status">That section is unavailable for this job.</p>}
  </nav>;
}

export function JourneySection({target, disabled, children}) {
  function back(event) {
    const nav=event.currentTarget.closest("details.job-details")?.querySelector('nav[aria-label="Recruitment journey"]');
    if(nav){nav.focus({preventScroll:true});nav.scrollIntoView({block:"start"});}
  }
  return <div data-journey-target={target} tabIndex={-1}>{children}<button type="button" disabled={disabled} onClick={back}>Back to recruitment journey</button></div>;
}
