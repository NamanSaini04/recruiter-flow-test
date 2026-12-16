# Recruiter workspace

AI by AI's staging app helps an invited recruiter save a client's job brief and find it on a later visit. The Next.js frontend is exported as static pages. FastAPI serves those pages on Railway and talks to Supabase Auth and the owner-scoped client and job tables.

## First visit

Start at [the staging landing page](https://recruiter-test-api-staging.up.railway.app/). You need a personal staging invitation for first-time account setup. The coordinator supplies that link directly.

1. Choose **Sign up**. Paste the complete invitation link, choose a password of at least eight characters and select **Create account**. Opening a personal link directly skips the paste step. A successful signup opens **Client workspace**.
2. Enter **Juniper Lantern Studio** under **New client name**, then choose **Add client**. This fictional events studio needs a coordinator for a Dubai event. Its newly created client record is selected automatically.
3. Under **Create a draft job**, enter **Events Coordinator** and **Dubai**. Choose **Save draft**. The job appears under **Jobs** with the **Draft** status.
4. Choose **Sign out**. On a later visit, select **Log in** from the landing page and enter the same recruiter credentials. Select **Juniper Lantern Studio** to see the saved draft.

The original passcode-based test flow is available under **Have a staging passcode?**. After passcode entry, registration uses the email-confirmation flow. A returning passcode tester can use the same entry on the login screen.

## Acceptance check

Give a first-time reviewer their own invitation and the task “Save an Events Coordinator role in Dubai for Juniper Lantern Studio, sign out and find it again.” The reviewer should complete it without coaching. Capture the landing page and the returned draft with fictional data. If an invitation has expired before setup, the coordinator must issue a fresh one. If a password was already set, use **Log in**.

For an ownership check, use a second invited recruiter in a separate browser profile. Create **Copper Kite Labs** and a **Reporting Analyst** draft in **Abu Dhabi**. After a fresh login each profile should list only its own client and job.

## Routes and access

| Screen | Route | Behaviour |
| --- | --- | --- |
| Landing | `/` | Public product introduction, example brief and account actions |
| Sign up | `/signup` | A first-time tester redeems a personal invitation and chooses a password |
| Log in | `/login` | A returning tester opens their own workspace |
| Personal invitation | `/invitation` | Routes the private link fragment to signup, or opens login on a plain visit |
| Client workspace | `/workspace` | Lists clients, creates drafts and signs out |

The UI calls FastAPI for invitation acceptance, password setup, session creation and sign-out. Client and job operations use the existing authenticated API and Supabase ownership policies. Personal invitation URLs contain a single-use credential. Use fictional data in review screenshots.
