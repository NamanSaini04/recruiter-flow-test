// Fictional users and intercepted responses only; never contacts a real service.
const assert=require("node:assert/strict"), {chromium}=require("playwright");
const A="fictional-setup-token-a",B="fictional-setup-token-b";
const CA="10000000-0000-4000-8000-000000000001",CB="10000000-0000-4000-8000-000000000002",CC="10000000-0000-4000-8000-000000000003";
const OA="10000000-0000-4000-8000-000000000004",OB="10000000-0000-4000-8000-000000000005",WA="10000000-0000-4000-8000-000000000006",WB="10000000-0000-4000-8000-000000000007";
const gate=()=>{let release,seen;return {waiting:new Promise(r=>release=r),arrived:new Promise(r=>seen=r),release:()=>release(),seen:()=>seen()};};
async function main(){
 const base=new URL(process.env.TEST_URL||"http://127.0.0.1:13000");
 if(base.protocol!=="http:"||!["localhost","127.0.0.1"].includes(base.hostname)||base.username||base.password)throw Error("Local frontend required.");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const page=await browser.newPage({viewport:{width:375,height:812}});page.setDefaultTimeout(12000);
 const records={
  [A]:{clients:[{id:CA,name:"Fictional Alpha"},{id:CB,name:"Fictional Beta"}],setup:null},
  [B]:{clients:[{id:CC,name:"Fictional Other"}],setup:{id:WB,owner_id:OB,display_name:"Other Recruiter",workspace_name:"Other Workspace",selected_client_id:null,selected_client_unavailable:true,revision:1}}
 };
 let firstLost=true, pendingLoss=false, failReconcile=false, nextReject=false, denied=false, deniedClientReads=0, held=null, heldToken=null, storedPending=null;
 await page.route("**/*",route=>{const r=route.request();return new URL(r.url()).origin===base.origin&&!['fetch','xhr'].includes(r.resourceType())?route.continue():route.abort();});
 await page.route(/^http:\/\/(?:localhost|127\.0\.0\.1):18135\//,async route=>{
  const req=route.request(),path=new URL(req.url()).pathname,method=req.method();
  if(method==="OPTIONS")return route.fulfill({status:204,headers:{"access-control-allow-origin":"*","access-control-allow-methods":"GET,POST,PUT,OPTIONS","access-control-allow-headers":"authorization,content-type"}});
  let status=200,data;
  if(path==="/session"&&method==="POST")data={access_token:A};
  else{
   const token=(req.headers().authorization||"").replace(/^Bearer /,"");assert.ok([A,B].includes(token));const account=records[token];
   if(path==="/clients"&&method==="GET"){if(denied&&token===A)deniedClientReads++;data=account.clients;}
   else if(path==="/recruiter/setup"&&method==="GET"){
    let stale;
    if(held&&heldToken===token){const waiting=held;waiting.seen();await waiting.waiting;stale=waiting.stale;}
    if(stale)data={setup:stale};
    else if(denied&&token===A){status=403;data={detail:"Unavailable"};}
    else if(failReconcile){failReconcile=false;status=503;data={detail:"Unavailable"};}
    else data={setup:account.setup};
   }else if(path==="/recruiter/setup"&&method==="PUT"){
    const body=req.postDataJSON();assert.equal(Object.hasOwn(body,"owner_id"),false);
    if(nextReject){nextReject=false;status=422;data={detail:"Invalid"};}
    else if(pendingLoss){pendingLoss=false;storedPending=body;failReconcile=true;return route.abort("failed");}
    else{
     if(storedPending){assert.deepEqual(body,storedPending);storedPending=null;}
     const prior=account.setup;
     if(body.expected_revision!==(prior?.revision||0)){status=409;data={detail:"Changed"};}
     else{
      account.setup={id:token===A?WA:WB,owner_id:token===A?OA:OB,display_name:body.display_name,workspace_name:body.workspace_name,selected_client_id:body.selected_client_id,selected_client_unavailable:false,revision:(prior?.revision||0)+1};
      if(firstLost&&token===A){firstLost=false;return route.abort("failed");}
      data={setup:account.setup};
     }
    }
   }else if(path.startsWith("/clients/")&&path.endsWith("/jobs")&&method==="GET"){
    const client=path.split("/")[2];assert.ok(account.clients.some(c=>c.id===client));data=[];
   }else{status=404;data={detail:"Unavailable"};}
  }
  try{return await route.fulfill({status,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(data)});}catch{/* canceled stale requests are expected */}
 });
 const panel=()=>page.getByRole("region",{name:"Recruiter workspace setup"});
 try{
  denied=true;
  await page.goto(new URL("/login",base).href);await page.getByLabel("Email",{exact:true}).fill("fictional@example.test");await page.getByLabel("Password",{exact:true}).fill("fictional-password-only");await page.getByRole("button",{name:"Log in",exact:true}).click();
  await panel().getByText("awaiting a recruiter assignment",{exact:false}).waitFor();
  assert.equal(deniedClientReads,0,"unapproved setup must not trigger a client fetch");
  assert.equal(await page.getByRole("button",{name:"Add client",exact:true}).count(),0);
  denied=false; held=gate(); heldToken=A;
  await panel().getByRole("button",{name:"Reload workspace"}).click();
  await held.arrived;
  assert.equal(await page.getByRole("button",{name:"Fictional Alpha"}).count(),0);
  assert.equal(await page.getByRole("button",{name:"Add client",exact:true}).isDisabled(),true);
  held.release();held=null;
  await panel().getByLabel("Recruiter name").fill("Fictional Recruiter");
  await panel().getByRole("button",{name:"Save recruiter setup"}).click();
  await panel().getByText("Workspace setup saved.").waitFor();
  assert.equal(records[A].setup.workspace_name,null);assert.equal(records[A].setup.selected_client_id,CA);
  await page.reload();await panel().getByLabel("Recruiter name").waitFor();assert.equal(await panel().getByLabel("Recruiter name").inputValue(),"Fictional Recruiter");
  await panel().getByLabel("Workspace name (optional)").fill("Fictional Workspace");
  nextReject=true;await panel().getByRole("button",{name:"Save setup changes"}).click();
  await panel().getByText("Setup was not saved.",{exact:false}).waitFor();assert.equal(await panel().getByLabel("Workspace name (optional)").isDisabled(),false);
  pendingLoss=true;await panel().getByRole("button",{name:"Save setup changes"}).click();
  await panel().getByRole("button",{name:"Retry same setup"}).waitFor();
  assert.equal(await panel().getByLabel("Workspace name (optional)").isDisabled(),true);
  await panel().getByRole("button",{name:"Retry same setup"}).click();await panel().getByText("Workspace setup saved.").waitFor();
  await panel().getByLabel("Workspace name (optional)").fill("Unsaved Workspace Name");
  await page.getByRole("button",{name:"Fictional Beta"}).click();await panel().getByText("Client selection saved.").waitFor();
  assert.equal(await panel().getByLabel("Workspace name (optional)").inputValue(),"Unsaved Workspace Name");
  assert.equal(records[A].setup.workspace_name,"Fictional Workspace");
  assert.equal(records[A].setup.selected_client_id,CB);await page.reload();
  await page.getByRole("button",{name:"Fictional Beta",pressed:true}).waitFor();
  assert.equal(await panel().getByLabel("Workspace name (optional)").inputValue(),"Fictional Workspace");
  const storage=await page.evaluate(()=>JSON.stringify(sessionStorage));assert.equal(storage.includes("Fictional Recruiter"),false);assert.equal(storage.includes("Fictional Workspace"),false);
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},B);
  await panel().getByText("previously selected client is unavailable",{exact:false}).waitFor();
  assert.equal(await page.getByRole("button",{name:"Fictional Alpha"}).count(),0);
  assert.equal(await page.getByRole("button",{name:"Fictional Other",pressed:true}).count(),0);
  await page.getByRole("button",{name:"Fictional Other"}).click();await page.getByRole("button",{name:"Fictional Other",pressed:true}).waitFor();
  assert.equal(records[B].setup.selected_client_id,CC);
  held=gate();heldToken=A;held.stale={...records[A].setup,workspace_name:"Stale Workspace"};
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},A);await held.arrived;
  const staleRequest=held;held=null;
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},B);
  await panel().getByLabel("Recruiter name").waitFor();
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},A);
  await panel().getByLabel("Workspace name (optional)").waitFor();
  assert.equal(await panel().getByLabel("Workspace name (optional)").inputValue(),"Fictional Workspace");
  staleRequest.release();await page.waitForTimeout(250);
  assert.equal(await panel().getByLabel("Workspace name (optional)").inputValue(),"Fictional Workspace");
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},B);
  await panel().getByLabel("Recruiter name").waitFor();
  held=gate();heldToken=A;denied=true;
  await page.evaluate(token=>{sessionStorage.setItem("session",token);window.dispatchEvent(new Event("pageshow"));},A);await held.arrived;
  assert.equal(await page.getByRole("button",{name:"Fictional Alpha"}).count(),0);held.release();held=null;
  await panel().getByText("Workspace access is unavailable.",{exact:false}).waitFor();
  await panel().getByText("awaiting a recruiter assignment",{exact:false}).waitFor();
  assert.equal(await page.getByRole("button",{name:"Fictional Alpha"}).count(),0);
  assert.equal(await page.getByRole("button",{name:"Add client",exact:true}).count(),0);
  assert.equal(deniedClientReads,0,"denied setup must not trigger a client fetch");
  denied=false;
  await panel().getByRole("button",{name:"Reload workspace"}).click();
  await panel().getByLabel("Workspace name (optional)").waitFor();
  assert.equal(await panel().getByLabel("Workspace name (optional)").inputValue(),"Fictional Workspace");
  console.log("PASS: fictional login, profile recovery, persisted selection, isolation and denial");
 }finally{await browser.close();}
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
