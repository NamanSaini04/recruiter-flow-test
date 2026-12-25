// Fictional local demo only. A fresh private DEMO_DB and loopback API are required.
const assert=require("node:assert/strict"),{chromium}=require("playwright");
async function main(){
 const front=new URL(process.env.TEST_URL||"http://127.0.0.1:13033"),api=new URL(process.env.TEST_API_URL||"http://127.0.0.1:18090");
 for(const url of [front,api])if(url.protocol!=="http:"||!["localhost","127.0.0.1"].includes(url.hostname)||url.username||url.password||!url.port)throw Error("A loopback-only demo is required.");
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",args:["--no-sandbox"]});
 const page=await browser.newPage({viewport:{width:375,height:812}});page.setDefaultTimeout(15000);
 page.on("dialog",dialog=>dialog.accept());
 await page.route("**/*",route=>{const origin=new URL(route.request().url()).origin;return [front.origin,api.origin].includes(origin)?route.continue():route.abort();});
 const panel=()=>page.getByRole("region",{name:"Recruiter workspace setup"});
 async function signIn(){
  await page.goto(new URL("/login",front).href);
  await page.getByLabel("Email",{exact:true}).fill("demo@example.test");
  await page.getByLabel("Password",{exact:true}).fill("fictional-onboarding-password");
  await page.getByRole("button",{name:"Log in",exact:true}).click();
  await panel().getByLabel("Recruiter name").waitFor();
 }
 try{
  await signIn();
  await panel().getByLabel("Recruiter name").fill("Fictional Recruiter");
  await panel().getByRole("button",{name:"Save recruiter setup"}).click();
  await panel().getByText("Workspace setup saved.").waitFor();
  await page.reload();await panel().getByLabel("Recruiter name").waitFor();
  assert.equal(await panel().getByLabel("Recruiter name").inputValue(),"Fictional Recruiter");
  await panel().getByLabel("Workspace name (optional)").fill("Fictional Workspace");
  await panel().getByRole("button",{name:"Save setup changes"}).click();await panel().getByText("Workspace setup saved.").waitFor();
  await page.getByLabel("New client name").fill("Fictional Alpha");await page.getByRole("button",{name:"Add client",exact:true}).click();
  await page.getByRole("button",{name:"Fictional Alpha",pressed:true}).waitFor();
  await panel().getByText("Client selection saved.").waitFor();
  await page.getByLabel("New client name").fill("Fictional Beta");await page.getByRole("button",{name:"Add client",exact:true}).click();
  await page.getByRole("button",{name:"Fictional Beta",pressed:true}).waitFor();
  await panel().getByText("Client selection saved.").waitFor();
  await page.getByRole("button",{name:"Fictional Alpha"}).click();await page.getByRole("button",{name:"Fictional Alpha",pressed:true}).waitFor();
  await page.getByLabel("Role title").fill("Fictional Engineer");
  await page.getByLabel("Location",{exact:true}).fill("Fictional location");
  await page.getByRole("button",{name:"Save draft",exact:true}).click();
  await page.getByText("Fictional Engineer",{exact:true}).waitFor();
  await page.getByText("View requisition details").click();
  await page.getByText("Edit the requisition to add a competency framework",{exact:false}).waitFor();
  await page.getByText("Approve the competency framework before preparing screening questions.",{exact:false}).waitFor();
  await page.getByRole("button",{name:"Sign out"}).click();await page.waitForURL(/\/login/);
  await signIn();
  assert.equal(await panel().getByLabel("Workspace name (optional)").inputValue(),"Fictional Workspace");
  await page.getByRole("button",{name:"Fictional Alpha",pressed:true}).waitFor();
  await page.getByText("Fictional Engineer",{exact:true}).waitFor();
  await page.getByRole("button",{name:"Review a draft job"}).click();
  await page.getByText("Edit the requisition to add a competency framework",{exact:false}).waitFor();
  await page.getByRole("button",{name:"Edit requisition"}).click();
  await page.getByRole("button",{name:"+ Add competency"}).click();
  await page.getByLabel("Competency name").fill("Fictional analysis");
  await page.getByLabel("Description",{exact:true}).fill("Reviews fictional evidence.");
  await page.getByRole("button",{name:"Save changes"}).click();
  await page.getByText("Requisition updated successfully.").waitFor();
  await page.getByRole("button",{name:"Approve competency framework"}).click();
  await page.getByText("Competency framework approved successfully.").waitFor();
  await page.getByRole("button",{name:"+ Add screening question"}).click();
  const question=page.getByRole("group",{name:"Question 1"});
  await question.locator("select").selectOption("Fictional analysis");
  await question.getByLabel("Screening question").fill("Describe a fictional example.");
  await question.locator("textarea").nth(1).fill("Review the example.");
  await page.getByRole("button",{name:"Save screening questionnaire"}).click();
  await page.getByRole("button",{name:"Approve screening questionnaire"}).click();
  await page.getByText("Screening questionnaire approved successfully.").waitFor();
  await page.getByRole("button",{name:"Activate requisition"}).click();
  await page.getByText("Requisition activated").waitFor();
  await page.reload();
  await page.getByText("View requisition details").click();
  await page.getByText("Requisition activated").waitFor();
  const storage=await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]));
  assert.equal(storage.includes("Fictional Recruiter"),false);assert.equal(storage.includes("Fictional Workspace"),false);assert.equal(storage.includes("Fictional Alpha"),false);
  console.log("PASS: fictional local login, workspace restoration, approved framework, screening and persisted activation");
 }catch(error){try{console.error((await page.locator("body").innerText({timeout:2000})).slice(0,2000));}catch{}throw error;}
 finally{await browser.close();}
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
