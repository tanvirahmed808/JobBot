# JobBot

Job-application bot jo aap ke apne Windows PC pe chalta hai. Koi bhi user account bana kar apna CV upload kare, bot usi CV se seekh kar us ke liye jobs dhoondta aur apply karta hai. Kisi AI service ya subscription ki zaroorat nahi.

## Pehli dafa (5 minute)

1. Python 3.10 ya naya install karein: https://www.python.org/downloads/
   Install ke waqt **"Add python.exe to PATH"** zaroor tick karein.
2. `install.bat` pe double-click karein (ek hi dafa).
3. `start.bat` pe double-click karein. Browser mein http://127.0.0.1:5005 khulega.
4. **Create account** karein (naam, email, password). Yeh account sirf is computer pe rehta hai.
5. **Set up your account** page:
   - CV upload karein. Bot us se naam, contact, skills, har skill ke saal, zabaanein aur search keywords nikalta hai.
   - Jo nikla hai woh check karein, jo ghalat ho theek karein. Orange khanay woh skills hain jin ke saal CV se saaf nahi hue: khud likhein ya skill hata dein.
   - Salary, start date, work permit jaise standard jawab dein, aur country likhein.
   - **Save**.
6. Dashboard pe **Start** dabayein. Bot ki apni browser window khulegi; pehli dafa us mein LinkedIn pe khud login karein.

## Bot kaise seekhta hai

| Aap kya karte hain | Bot kya seekhta hai |
|---|---|
| CV upload (ya naya CV, "Learn from CV" tab) | Profile, skills aur saal, zabaanein, search keywords, aur kaunsi technologies ki jobs chhorni hain |
| Skills tab mein skill add | Us skill wale khule sawal khud hal ho jate hain aur ruki hui jobs dobara queue mein aati hain |
| Questions tab mein jawab | Jawab save hota hai; wahi sawal dobara nahi poochta |
| "Kitne saal X ke saath?" ka jawab | X aap ki skills mein add ho jata hai, to doosri zabaan ya lafzon mein wahi sawal bhi hal |
| Milta julta sawal pehle jawab diya ho | Purana jawab suggestion mein dikhata hai; aap ke click ke baghair use nahi karta |

Yeh AI model nahi hai. Yeh rules aur aap ke diye hue jawabon se chalta hai, aur jo nahi jaanta woh poochta hai, andaza nahi lagata.

## Zaroori baatein

- **Dry run shuru mein ON hai.** Bot form bharta hai lekin submit nahi karta. Jobs tab mein dekh lein ke sab theek bhar raha hai, phir Settings mein dry run OFF karein aur Jobs tab mein "Re-queue dry-run jobs" dabayein.
- **CV se nikle saal ek andaza hain**, CV ki tareekhon se. Save karne se pehle zaroor check karein: yeh numbers applications mein jate hain.
- **Captcha bot hal nahi karta.** Ruk kar intezar karta hai ke aap uski browser window mein tick kar dein. Kuch sites (maslan Recruitee) "Send" ke baad chhupa hua captcha dikhati hain: tab job "needs you" mein jati hai aur us ka page tab mein khula rehta hai. Agar note mein likha ho "the site did not confirm", to application ghaliban nahi gayi: tab mein dekh kar khud bhej dein.
- **LinkedIn ki external jobs:** jis job pe Easy Apply nahi hota, bot LinkedIn ka "Apply" button khol kar company ki apni site pe khud form bharta hai. Settings mein "LinkedIn jobs without Easy Apply" se yeh band ho sakta hai. **LinkedIn ki warning:** LinkedIn "too many requests" kahe to bot 20 minute rukta hai aur phir aahista chalta hai; warning ya security check aaye to LinkedIn kal tak band, queue mehfooz. Yeh applications LinkedIn ki Easy Apply limit mein nahi gini jati: in ki apni limit hai ("Daily limit" ka tick Start ke paas; tick na ho to koi limit nahi).
- **Account / password wali sites** (Workday, SuccessFactors, JOIN waghera) pe bot apply nahi karta; woh "needs you" mein aati hain, company site ke link ke saath.
- **Kis din kahan apply kia.** Jobs tab mein "Applied" chunein: applications din ke hisaab se dikhti hain, har ek ke saath site ka naam. "Applied from ... to ..." mein tareekh dein, ya Today / Yesterday / Last 7 days dabayein. "Download CSV" wahi filter le kar file banata hai (`applied_on` aur `site` ke saath). Jo job site pe pehle se "applied" mili us ki tareekh maloom nahi hoti, woh alag neeche dikhti hai.
- **Filters: kahan apply hua.** Jobs tab mein status ke saath "All places" ki list hai: LinkedIn, Personio, doosre job portals (Recruitee, Greenhouse, JOIN ...) aur "Company sites" - har ek ke saath ginti. Saath search box hai (title, company, site, note). "Captcha jobs (N)" button (ya status mein "Needs you: stopped at a captcha") sirf woh jobs dikhata hai jin ka form bhar gaya tha aur captcha pe ruk gayin - bot captcha khud kabhi hal nahi karta, aap tab mein tick kar ke bhej dein ya "retry" dabayein. "Clear filters" sab hata deta hai; "Download CSV" wahi filters le kar file banata hai (naya column `place`). Dashboard pe tiles aur "Applied where" ke buttons dabane se wahi jobs khul jati hain, aur Activity ki list ka apna filter hai (applications sent / waiting for me / problems / search).
- **Start ke saath do lists.** Upar Start button ke saath do dropdown hain: (1) kahan apply karna hai - "Apply everywhere", "LinkedIn only", ya koi ek portal; (2) kitni purani jobs - pichhle 2, 6, 12, 24 ghante, 2, 3, 7, 14 ya 30 din, ya "Custom time…" jahan aap khud likhte hain (`2 hours`, `5 din`, `1 week`). LinkedIn bilkul isi waqt pe chalta hai; doosre portals sirf "din / hafta / mahina" jante hain, is liye agla bara le lete hain. Queue mein pari purani jobs (jo search ne is waqt se pehle dhoondi thin) intezar karti hain, un par apply nahi hota; aap ke khud diye hue links aur woh jobs jin par bot pehle kaam kar chuka hai is se mustasna hain. Chun kar Start dabayein. Bot chal raha ho to lists band rehti hain: pehle Stop, phir nayi jagah chun kar Start.
- **Ek window ya alag window (Settings ka ek check).** "One window for everything" OFF (default): bot apni alag Chrome window mein kaam karta hai, dashboard aap ke browser mein. ON: Start par dashboard bhi bot ki window mein ek tab ban kar khulta hai (wahan ek dafa login karein, yaad rehta hai). Bot aap ke rozmarra wale Chrome ke andar nahi chal sakta: Chrome apni asli profile kisi program ko control karne nahi deta.
- **Ek waqt mein ek hi dashboard.** `start.bat` do dafa chal jaye to doosri window bata kar band ho jati hai ("JobBot is ALREADY RUNNING"): do dashboard do bot chalate aur ek hi job par do dafa apply hota.
- **Rule sirf saaf sawal ka jawab deta hai.** Site ka "(required)" nishan, ulta sawal ("without sponsorship"), kisi aur ke bare mein khana ("Name of your employer"), ya aisa sawal jo profile mein nahi (kisi khaas degree, kisi tool ka tajurba) - in sab par bot andaza nahi lagata, aap se poochta hai. Jo list bot set na kar sake (site ne chhupa rakhi ho) us par form bheja nahi jata, job "needs you" mein jati hai.
- **Job ke mutabiq CV (check ON ho to).** Bot aap ki CV ko nahi badalta: us ke aage ek page lagata hai jis mein sirf woh skills hoti hain jo aap ki Skills list mein hain AUR job ki description mein naam se likhi hain (menu, cookie note, form ke sawal aur "similar jobs" nahi gine jate; "the rest", "react quickly" jaise aam lafz skill nahi gine jate), aap ke likhe hue saalon ke saath. File ke naam mein company aur job number hota hai, aur LinkedIn pe yeh CV hamesha nayi upload hoti hai (pehle se rakhi hui file nahi li jati). Koi AI nahi, kuch bahar nahi jata, kuch naya nahi ghara jata. Job mein aap ki 2 se kam skills hon, CV PDF na ho, ya kuch ghalat ho jaye to wahi purani CV jati hai. Banayi hui CV `data/<id>/files/tailored/<job number>/` mein rehti hai aur Jobs tab mein us job ke saath "CV made for this job" ka link aata hai. Check Dashboard pe (aur Settings mein) hai: "Make a CV for each job". Check OFF (default) = hamesha wahi CV.
- **Extra cheezein (sab OFF/khali jab tak aap Settings mein na bharein; khali ho to bot bilkul pehle jaisa chalta hai).**
  - *Match score:* har job ke saath "match N%" - job jo skills naam se maangti hai un mein se kitni aap ki Skills list mein hain. "Match: skip a job when fewer than this %" mein number likhein (0 = band) to us se kam wali job skip hoti hai. Jo link aap khud add karein woh kabhi skip nahi hota; jis job mein 3 se kam skills pehchani jayein us par score nahi lagta aur woh skip nahi hoti.
  - *Block list:* "Companies NOT to apply to" mein company ke naam (comma ya nayi line). Un par bot apply nahi karta, job "skipped" ho jati hai.
  - *Kaam ke ghante:* "Working hours" mein `9-18` ya `22-6`. Is ke bahar bot intezar karta hai. Khali = har waqt.
  - *Cover letter har job ke liye:* check ON karein aur apna letter "My cover letter text" mein likhein. Bot sirf `{company}`, `{position}`, `{name}`, `{date}` bharta hai, khud kuch nahi likhta. Company ya position maloom na ho to aap ki aam cover letter file jati hai.
  - *Jawab ka hisaab aur follow-up:* Jobs tab mein applied job ke saath list hai: interview / rejected / offer. Dashboard par ginti dikhti hai. Jis application ko "Follow-up" ke dinon (default 7) tak koi jawab na mile woh Jobs ke filter "follow-up" mein aati hai. Bot khud kisi ko e-mail nahi bhejta.
  - *E-mail khabar:* "E-mail me when the bot needs me" ON karein, mail server (jaise `smtp.gmail.com`), apna address aur us account ka **app password** bharein (Gmail: Google account > Security > App passwords; aam password nahi chalta), phir "Send a test e-mail" dabayein. Bot tab mail karta hai jab sawal, captcha ya atki hui job ho (20 minute mein zyada se zyada ek mail) aur din mein ek dafa summary. Password sirf is PC par `data/` mein rehta hai.
- **LinkedIn ki search.** LinkedIn apna purana job search band kar raha hai aur purane filter codes par note dikhata hai ("You're now using AI-powered job search"). Bot is liye pehle LinkedIn ke naye search page par lafzon mein search karta hai (jaise "C# Developer in Germany posted in the past week"); wahan kuch na mile to purane address par jata hai. Woh note bot ki window mein chhupa diya jata hai. Search jo job laye us par apply hota hai. Settings mein "LinkedIn: skip a job when its own page says it is older…" ON karein to bot job ke apne page par us ki umar parhta hai aur setting se saaf purani job skip karta hai (default OFF). Do searches ke beech 8-20 second ka waqfa hai (Settings mein "Pause between two LinkedIn searches" se badlein).
- **Bot ki browser window band ho jaye.** Bot use khud dobara kholta hai aur kaam jari rakhta hai (ek run mein 3 dafa tak; Settings mein "When the bot's browser window gets closed" se band kar sakte hain). Bot rokna ho to Stop dabayein.
- **Ek hi jagah pe chalana.** Dashboard pe "Where should the bot apply?" ke buttons: Everything, LinkedIn, aur har portal ka apna button. Button dabane se bot sirf wahin dhoondta aur apply karta hai. Jis portal ka "Login page" bhara ho (Indeed, StepStone) wahan bot pehle woh page kholta hai aur intezar karta hai; aap khud login karein aur Dashboard pe "I am logged in" dabayein. Bot password kabhi nahi likhta.
- **Jawab milte hi job khud wapas queue mein.** Jis job ke saare sawalon ke jawab aa jayein woh khud dobara try hoti hai. Agar form phir wahi sawal pooche jis ka jawab maujood hai, to bot baar baar nahi ghoomta: job "needs you" mein chali jati hai. "Needs you" wali job khud kabhi dobara nahi chalti (ho sakta hai aap ne use haath se mukammal kar liya ho); us ke liye Jobs tab mein "retry" dabayein.
- **Aap ka jawab sirf tab lagta hai jab woh form ke options mein bilkul wahi ho.** "3" se "30 Tage" ya "Male" se "Female" kabhi nahi chuna jata. Agar kisi site pe wahi sawal doosre options ke saath aaye, to bot woh sawal un options ke saath ek baar aur poochta hai; pehla jawab baqi sites ke liye waisa hi rehta hai.
- **Bot atak jaye to rukta nahi.** Jis job pe woh atke ("needs you": captcha, login wali site, form samajh na aaye) us ka page ek tab mein khula chhor deta hai aur agli job pe chala jata hai. Aap us tab mein khud mukammal karein, phir Jobs tab mein us job ko "applied" kar dein. Settings mein "When the bot is stuck on a job" se yeh band ho sakta hai; ziada se ziada 8 aisi tabs khuli rehti hain.
- **Sawal English mein bhi.** Questions tab mein har sawal apne asli lafzon mein hota hai (jaise site ne poocha) aur us ke neeche English tarjuma, options ke saath bhi. Is ke liye sirf sawal aur options ka text ek muft online translator ko jata hai, aap ki profile ya jawab nahi. Settings mein "Questions tab: show an English translation" se band ho sakta hai. Jawab hamesha asli option hi save hota hai.
- **Bot zyada sawal khud jawab deta hai, lekin sirf aap ki di hui maloomat se.** Haan/nahi wale sawal jo text box ke saath aayein (relocate, work permit, visa sponsorship, EU citizen, degree, on-site) profile se "Yes"/"No" likhe jate hain; "aap kahan rehte hain" aur "aap ne job ka kahan suna" bhi profile se. Wahi sawal agar sirf "(required)" jaise nishan ke farq se dobara aaye to pehla jawab lag jata hai. Jo sawal haan/nahi se zyada maange ("if yes, how many?", "describe...") ya jis ka jawab profile mein na ho, woh pehle ki tarah aap se poocha jata hai: bot andaza nahi lagata.
- **Introduction video.** "Profile & answers" mein video upload karein: jis form mein video ka upload field ho wahan bot khud laga deta hai. Jahan form video ka *link* maange, us ke liye profile mein "Link to your introduction video" bharein (YouTube ya Drive ka link, jo aap khud banayein).
- **Restart ke baad khud chalu.** Settings mein "After the dashboard is restarted: start the bot again by itself" ON ho to dashboard dobara start hone par bot khud chal parta hai, agar pehle chal raha tha. Stop dabane ke baad woh band hi rehta hai. Shuru mein yeh OFF hota hai.
- **Dropdown wale sawal** (Greenhouse jaisi sites ke custom dropdown) apne asli options ke saath pooche jate hain; bot un mein se hi chunta hai.
- **Wahi sawal doosre lafzon mein.** Jo sawal aap pehle jawab de chuke hain woh agar thore badle lafzon mein aaye (Postcode / Postal code / ZIP, City / Town) aur us ke ahem lafz, number aur "not" wahi hon, to pehla jawab lag jata hai aur Activity mein likha jata hai kis purane sawal se liya. Agar aise sawalon ke aap ne alag alag jawab diye hon to bot poochta hai. Settings: "A question that says the same as one you already answered…".
- **Skill wale haan/nahi sawal Skills list se.** "Do you have experience with LLMs / RAG / Python?" jaise sawal: skill aap ki Skills list mein ho to "Yes", warna bot poochta hai (kabhi khud "No" nahi likhta).
- **"Most recent employer" / "Current company".** "Profile & answers" mein "Current / most recent employer" ek dafa likh dein; jo form sirf yahi pooche wahan bot wahi likhta hai ("Current job title" bhi profile se). Bot yeh naam CV se khud nahi nikalta (CV ki layout se ghalat company uth sakti hai); khana khali ho to poochta hai.
- **Optional sawal chhor diye jate hain.** Jis sawal par site "optional" likhe (aur LinkedIn pe jo zaroori na ho) aur jis ka jawab bot ke paas na ho, woh khali rehta hai aur aap se nahi poocha jata. Settings: "Optional questions: leave them empty instead of asking me".
- **Har mulk ki apni CV.** "Profile & answers" mein "Which CV for which country": pehle "This CV is for" mein chunein - "All countries" (sab ke liye) ya ek mulk - phir file chunein (jaise Germany ke liye alag CV). Us mulk ki jobs par wahi CV jati hai; baqi par aam CV. File hatane ke liye us mulk par "use the usual CV".
- **Dashboard mulk ke hisaab se.** Dashboard par "By country" table: har mulk mein kitni applications gayin, aaj kitni, kitni aap ka intezar kar rahi hain, kitni queue mein. Number dabane se woh jobs khulti hain. Jobs tab mein mulk ka filter hai aur CSV mein `country` column.
- **CV upload na ho.** Kuch sites (Greenhouse) CV fauran upload karti hain aur kharab internet par atak jati hain. Bot page dobara khol kar 4 dafa tak koshish karta hai, phir job "needs you" mein jati hai.
- **E-mail wala security code.** Kuch sites (Greenhouse) Submit ke baad aap ko e-mail par code bhejti hain. Bot ruk jata hai aur Dashboard par ek khana dikhata hai: code wahan likh kar "Send" dabayein, bot use site par likh kar application bhej deta hai. Bot aap ki e-mail nahi parhta. 10 minute (Settings: "A site e-mails me a security code: minutes the bot waits…") tak code na aaye to job "needs you" mein jati hai aur tab khuli rehti hai.
- **Accounts.** Jo pehla account banta hai woh admin hai. "Account" tab: naam aur password badlein (badalne par baqi sab jagah se logout). Admin ka "Users" tab: accounts ki list, password link, switch off, delete, naye accounts band karna, aur password links ke liye mail server. Login page par "Forgot password?" (mail server bhara ho to).
- **Kai users ek saath.** Har user ka apna bot apni Chrome window mein chalta hai; ek saath zyada se zyada 3 (`JOBBOT_MAX_BOTS`).
- **Server par chalana.** [DEPLOY.md](DEPLOY.md) dekhein: Docker, https, aur "Browser" tab jahan user bot ki window site ke andar dekhta aur chalata hai.
- **LinkedIn ka risk:** LinkedIn ki terms automation mana karti hain. Har user apne account ka risk khud uthata hai. Daily limit aur waqfa isi liye hai.
- **Ek waqt mein ek user:** ek PC pe kai accounts ban sakte hain, har ek ka data alag hai, lekin bot ek waqt mein ek hi user ke liye chalta hai.
- Scanned (tasveer wala) CV nahi parha jata; text wala PDF ya DOCX dein.

## Data kahan hai

- `data/users.db`: accounts (password hash ki shakal mein).
- `data/<number>/`: har user ka apna folder: `jobbot.db` (settings, jobs, jawab), `files/` (CV), `browser_profile/` (LinkedIn login).
- Backup ke liye `data` folder copy karein. Yeh folder kisi ko na dein.

## Naya portal add karna

Job portals tab → "+ Add portal". Search address mein `{keyword}` aur `{location}` likhein, aur woh hissa jo us site ke har job link mein hota hai. Ek-do links ke liye Dashboard pe "Add job links yourself" sab se aasan hai.

## Kya test hua hai, kya nahi

`tests/` folder mein: jawab engine (69 asli sawal), CV parser, form bharna, sawal poochna aur jawab ke baad dobara apply, Easy Apply ka flow, LinkedIn ki external job (company site) ka flow, ajeeb banawat wale haan/nahi sawal (`test_radio.py`), jawab aur options ka bilkul milna (`test_options.py`), khud jawab, video aur restart ke baad chalu hona (`test_auto.py`), job ke mutabiq CV aur "pichhle N din" (`test_tailor.py`), page ka apna default jawab nahi hota, search box aur uploads (`test_defaults.py`), atki hui job ki tab (`test_tabs.py`), tarjuma (`test_translate.py`), apply ki tareekh ka filter (`test_dates.py`), ek target pe chalana aur khud dobara queue (`test_targets.py`), aur rules ko dhoka dene wale sawal - "(required)" ka nishan, ulta sawal, kisi aur ke bare mein khana (`test_rules.py`), ek tab ki save doosri tab ki setting nahi mitati aur ghanton wali list (`test_settings.py`), aur match score, block list, kaam ke ghante, cover letter, jawab ka hisaab aur e-mail (`test_addons.py`; e-mail ka test asli mail server par nahi gaya). Form aur LinkedIn ke tests **namuna (fake) pages** pe hain.

**Asli LinkedIn aur asli company sites pe is bot ne abhi koi application nahi bheji.** Pehle dry run mein chalayein. LinkedIn apna page badalta rehta hai; Easy Apply ya external "Apply" button atke to `bot/linkedin.py` dekhna hoga.

## Code

`app.py` dashboard aur accounts · `bot/cvparse.py` CV reader · `bot/answers.py` jawab ke rules · `bot/forms.py` form reader/filler · `bot/linkedin.py` · `bot/ats.py` company sites · `bot/discover.py` portals · `bot/runner.py` loop · `bot/translate.py` sawalon ka English tarjuma · `bot/db.py` storage

## Keeps going by itself

- **Watchdog.** A bot that shows no sign of life for 15 minutes gets its own browser window closed and opens a new one;
  if even that does not bring it back, the run is replaced by a fresh one (with "start again by itself" on) or stopped.
- **No internet / slow site.** A page that does not load is tried again (2 times in all, setting "Tries per job"; the same when it is stuck in the form before Send) and the bot waits for the
  connection; such a job is not counted as failed.
- **More kinds of company pages.** Buttons like "Apply now!" or "Bewerbungsformular ausfüllen", forms that open by a
  click on the same page, dropdowns without a readable list, closed jobs (404 pages), companies that only take
  e-mail applications (said so in the note). Hidden fields that are traps for robots are left empty.
- **Dashboard: "Why N jobs need you".** The waiting jobs grouped by reason, with what to do and a "Try again" button
  per reason.

## Choosing better, not just more (all off or harmless until you set them, under Settings)

- **One application per job** (on): the same title at the same company - another city, posted twice - is applied to once.
- **My yes or no**: a job whose match is under the % you set is not applied to; it waits on the Jobs tab
  ("Your yes or no") with "Yes, apply" and "skip". The Dashboard says how many wait.
- **Filters**: leave out jobs that say "no visa sponsorship", jobs whose text contains your words, and jobs that name
  a yearly salary below your minimum. Links you add yourself and jobs you said yes to are never held back.
- **What works** (Dashboard): interviews, offers and rejections by place and by country, once answers came back.
- **Write e-mail**: for a company that only takes e-mail applications, the button opens your own mail program with
  the address, subject and letter. You attach the CV and send it; the bot sends nothing.
- **AI drafts**: a "Draft with AI" button on the Questions tab. Claude writes a draft from your profile, skills and CV
  with **your own Anthropic API key** (billed to it; that text is sent to Anthropic). The draft is only put into the
  box: you read it and press Save. It is told never to invent facts and to mark what is missing in [brackets].
- **Read my mailbox** (IMAP, read-only): a rejection or an invitation is written onto the application, and the
  security code a site e-mails is typed in for you. Use an app password. Only clear wording counts; change a wrong
  mark on the Jobs tab.

## The bot learns

- **By itself** (setting "Learn by itself"): when the fixed wordings find no Apply button, the bot tries what else on the
  page looks like one (never Login, LinkedIn, job alerts) and remembers, per site, the button behind which the form came
  up. Earlier jobs of that site that had "no form" are NOT sent again by the bot itself (you may have sent one by hand
  meanwhile): the Improvements list says how many can go through now, and "Try again" on the Dashboard does it. What
  stops working is forgotten.
- **From you** (setting "Learn from me"): in a tab the bot left open because it was stuck, it notes the button you press
  and the answers you type. The button is used on the next job of that site; an answer goes to your profile or your
  answers and is filled in from then on. When the site confirms your application there, the job is marked as applied.
  Passwords, codes, card numbers and files are never noted.
- The Dashboard shows "What the bot learned". The bot never makes up an answer: it only repeats what you gave it.

## The bot's own model (setting "Own model")

`bot/brain.py` is a small model the bot trains itself, on this PC, without any subscription or internet. All of the
algorithm is in that one file:

- **What it learns.** "job": will an application on this job go through by itself? (the site, the kind of site, the
  company, what happened with that company's jobs before - only what is known *before* the job is opened).
  "button": does a button with these words open an application form? It starts with wordings in several languages and
  learns from every button the bot tried and every button you pressed.
- **It never stops training.** After every application it takes one training step; every few examples it trains again
  from the start on everything. Newer examples count more than old ones.
- **It tests itself.** Five times it is trained on four fifths of the examples and asked about the fifth.
- **It tunes itself.** It tries other settings of its own and keeps those that do better on that test.
- **It is checked against real life.** Before every job it writes down what it expects; afterwards it looks whether it
  was right. A model that is wrong in real life is switched off, whatever its test says; the fixed rules decide then.
- **It stays curious.** A site it knows little about gets a small bonus, so it is tried.
- **What it is used for.** Jobs most likely to go through are taken first (none is left out; the job list shows the
  chance and what it rests on). The likeliest Apply button is tried first, also in a language no fixed rule knows.
- The Dashboard shows the model (examples, own test, right in real life), the share of jobs that went through by
  themselves this week against last week, and under "Improvements" what the bot got better at after each application.
- It never makes up an answer to a question.

## More the bot does by itself now

- A form inside a frame (the company's applicant system built into its page) is opened directly; a form that loads a
  moment after the page is waited for; a "load the form" button is pressed.
- A site that turns the form down and names what is missing ("Missing entry for required field: ...") becomes a
  question for you instead of a whole form: with your answer the job is tried again by itself.
- A site's own "error while sending, try again" is tried once more, then handed to you with that exact reason.
- A Send button in words no rule knows: the one submit button of the form itself is used, and remembered for the site.
- A site's own words for "sent" are learned when you press "I applied" after sending in the open tab.
- "No form found" is no longer said where the truth is "this site wants an account" or "a robot check stands before
  the job".

## Sites that want an account (setting "Make accounts for me", OFF unless you switch it on)

`bot/accounts.py`. With the setting on, the bot makes ONE account per site with your name and e-mail from the profile
and a password it makes up for that site alone, and logs in with it next time. The accounts are listed under "Profile"
(site, e-mail, password - show, copy, forget). Not in a dry run. Captchas stay with you; an e-mail the site wants
confirmed is confirmed by you (or read from your mailbox when "Read my mailbox" is on). Passwords are kept encrypted in
your data folder (`accounts.key` lies next to them - keep the `data` folder private).

One account per address (`jobs.acme.com` and `acme.teamtailor.com` are two): a password made for one company is never
typed at another.

## Safety checks around Send (bot/ats.py, bot/runner.py)

- **"Sent" needs proof.** A form page that carries "thank you" / "success" in its text or address from the start
  (a "Customer Success Manager" job) confirms nothing: there only the form being gone counts (`ats.sent`).
- **Never a second Send.** After Send was clicked the bot never opens the application again in the same try. An error
  text of the site counts only when it was not on the page before Send.
- **Only the application form.** A frame is opened only when it holds a real form (not a newsletter or contact
  embed), and the Send fallback only presses the button of a form with an upload or several boxes.
- **Open tabs.** A job is marked "applied" by the bot only when you pressed something on the application form in that
  tab, the form is gone and the site confirms. "Thank you for registering" is no application.
- **Passwords.** A password box on a form is never a question on the Dashboard and never kept with the answers. A box
  that was a password box stays unseen by "Learn from me" when "show password" turns it into text; one-time codes too.
- **What is shared between users of one server:** only buttons the bot found itself - never one you pressed.

## What the model looks at (bot/brain.py)

Only what is known before a job is opened: the company, the site and its kind, where other jobs of the company led,
and - new - whether LinkedIn's own list said "Easy Apply" for it (`jobs.badge`). A browser or network error is not
held against a site, a job that is in the queue again loses its old result, and every example carries the day it
happened. On the real history (165 jobs, 4 days) the model is right in about 81% of the jobs it had not seen; five
other ways of training (averaging, bagging, dropping rare things, other weights for old failures) did not beat that,
so it is new knowledge, not another formula, that makes it better.

## CV per country

`config.country_of(place)`: "Germany", "Berlin, Germany", "München, Bayern, Deutschland" and "Germany (Remote)" are all
Germany. A job without a place gets the usual CV.

## Answer new questions by itself (setting, OFF unless you switch it on)

A question nobody answered yet normally stops the job until you answer it. Switch it on with the tick box "Auto answers" next to Start
(or in Settings). The answer then comes from what you told the bot:

- **Experience with X**: X is in your Skills or in one of your CVs - Yes. Nothing of it is there - No, or 0 years. Only
  something close to it (healthcare, and a hospital system in the CV), half of a list, or project management and the like -
  you are asked. A field of work takes the years of its skills ("databases" = SQL Server). `auto_experience` = Yes or No
  sends that answer every time instead; `auto_years` is the number for years the bot cannot tell.
- **Unclear from Skills and CV** (`auto_unclear`, on): not asked, the smaller claim is taken - No, fewer years (from the dates of
  the jobs in the CV that name it), the level that fits the years. Written questions get sentences that stand in your CV.
- **About you**: never worked at the company you apply to (it is not in the CV), no permit or citizenship of another country
  when the profile has none, where you live, languages, notice period, phone type. Voluntary statements (disability, veteran,
  ethnicity): what you told before, else "decline". Convictions and the like: what you told once, else asked.
- **The same fact in other words** (non-compete, government employee): your earlier answer.
- **"If yes, which ones?"** after a question answered with No: N/A.
- **"Why this job?" / "about yourself"**: a few sentences from your profile, or your own text (`auto_text`).

Never made up: a permit, a certificate, sales results, a conviction, a start date. A salary in another currency is
what you said in that currency before, else yours converted roughly. Those come
from the profile or are asked once. Every answer given this way is in the Improvements list and on the Questions tab, where you
can change it. With the setting off, the Questions tab has these answers filled in already: check them and press Save.

LinkedIn Easy Apply: when LinkedIn stays on a step, a box it needs was not marked as required. The bot then fills (or asks)
every empty box and tries once more; if it still stays, the job's note says which box and what LinkedIn says.

## Demo for a screenshot (start_demo.bat)

`start_demo.bat` opens the dashboard at http://127.0.0.1:5006 with a made-up "Demo User", companies and jobs, and the
label "Demo data" on every page. It has its own folder `data_demo/` (made new at every start) and never opens `data/`. It
can only be looked at: the bot does not start, nothing is saved, no other site is opened. It can run next to the real one.

## Country chunna (Start ke paas)

"All countries" par click karke ek ya zyada countries tick karein: bot sirf wahin search aur apply karta hai. Baqi countries ki jobs
queue mein rehti hain. Koi tick na ho to saari countries. Chalte hue bhi badal sakte hain: jo job chal rahi hai us ke baad lagta hai.

## Kis din kahan apply hua

Dashboard par "Applied: which day, where": overall ginti, ya From/to (Today, Yesterday, Last 7 days ...) chun kar sirf un dinon ki:
har din kitni applications gayin aur kahan (LinkedIn, Personio, company site ...), aur mulk. "Show jobs" us din ki jobs kholta hai.

## Mushkil field: baqi form phir bhi bharta hai

Form mein aisi cheez ho jo sirf aap kar sakte hain (file jo bot ke paas nahi, password, na parhi jane wali list), to bot baqi sab
bharta hai, kuch bhejta nahi, tab khula chhorta hai aur agli job par jata hai. Stop dabane par bot ka browser aur ye tabs band ho jate hain;
"Finish it myself" bhare hue jawab phir bhi dikhata hai.

## Ek site, ek dafa

Kisi site par login ya robot check aaye to 24 ghante tak us site ki baqi jobs nahi kholi jatin: wo "need you" mein link ke saath aa jati
hain, magar wahi login page baar baar nahi khulta. "retry" dabane se zaroor khulti hai. Ek hi page par button do dafa se zyada nahi dabaya jata.

## Public job lists (LinkedIn ke baghair)

Do naye portals ("Job portals" tab): "Arbeitnow" aur "Company job lists". Ye wo lists hain jo sites khud programs ke liye deti hain
(Greenhouse, Lever, Personio, Recruitee): na login, na browser, aur har job seedha company ke apne form par. Jis company ka form bot ek
dafa dekh le, us ki baqi jobs bhi agli dafa khud check hoti hain. Aap ke bare mein kuch nahi bheja jata, sirf list mangi jati hai.

## Bot "idle" ho jaye

"idle: no new jobs" ka matlab band hona nahi: chuni hui countries aur muddat (maslan Germany, last 24 hours) ki saari jobs ho gayin, aur
bot agli search ka intezar karta hai. Dashboard batata hai kab. "Search now" foran search karta hai. Zyada jobs ke liye zyada countries ya
lambi muddat chunein: chalte bot par bhi foran lagta hai. Settings: "Search for new jobs every", "Pages read of each LinkedIn search".

## Sawal cancel karna

Questions tab mein har khule sawal ke saath "Cancel" (ya sab ke liye "Cancel all"): sawal dobara nahi poochha jata aur jo job us ka
intezar kar rahi thi woh list se hat jati hai. Kisi aur form mein wahi sawal aaye to bot baqi form bhar kar tab khula chhorta hai.
"Ask again" sawal aur us ki job wapas lata hai.

## Queue saaf karna

Dashboard par "Clear queue" (Jobs tab mein bhi): intezar karne wali saari jobs hat jati hain aur kahin gini nahi jatin; kuch bheja ya delete nahi hota.
Bot chal raha ho to jo job us waqt bhar rahi hai woh poori hoti hai, phir nayi jobs ki search. "Put ... back" aakhri saaf ki hui
jobs wapas queue mein daal deta hai.

"Clear need you", "Clear failed" aur "Clear skipped" un jobs ko Dashboard se chhupa dete hain. Bot unhein dobara try nahi karta aur
"Show ... again" se wapas aa jati hain. Jobs tab mein filter "Cleared by you" unhein dikhata hai.

## Remote jobs only (Search & countries)

A tick box: LinkedIn is asked with its own "Remote" filter and the word "remote"; portal searches get the word "remote".
Jobs that are in the queue already are not touched.

## Finish it myself (jobs stopped at a captcha)

In the bot's window a captcha can answer "error" even when YOU solve it: the site sees that a program drives that
browser. The bot does not hide that. Instead, Jobs -> "Finish it myself" opens the form in your own browser, with every
answer the bot had filled in ready to copy, and the right CV to download. Passwords are never kept there.
