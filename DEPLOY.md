# JobBot ko server par chalana

Server par har user apna account banata hai, apni CV aur jawab rakhta hai, aur us ka bot server par apni Chrome window mein chalta hai. Woh window site ke **"Browser"** tab mein dikhti hai: user wahin se LinkedIn / job portal par login karta hai aur captcha tick karta hai.

## Pehle yeh jaan lein

- **LinkedIn ka risk barh jata hai.** Server (datacenter) ke IP se login par LinkedIn zyada shak karta hai: baar baar "verify" ya account band. Yeh JobBot theek nahi kar sakta. Users ko pehle batayein.
- **Aap un ke sessions ke zimmedar hain.** Har user ka LinkedIn login server ke `data/<id>/browser_profile` mein rehta hai. Jo server mein ghus jaye woh un accounts mein ghus sakta hai. Server ko update rakhein, `data/` ka backup encrypted rakhein, SSH sirf key se.
- **Password.** User apna LinkedIn password "Browser" tab mein khud likhta hai; woh site se guzar kar seedha us ki Chrome window mein jata hai. JobBot use log ya database mein nahi likhta. Is liye site **sirf https** par chalayein.
- **Captcha** bot hal nahi karta: user "Browser" tab mein khud tick karta hai.
- **Memory.** Har chalta bot ek Chrome hai, taqreeban 1 GB. 4 GB server = 2-3 bots ek saath. Is se zyada users Start dabayein to unhein "busy" ka message milta hai.

## Chalana (Docker)

Zaroorat: ek Linux server (kam se kam 4 GB RAM), Docker, aur ek domain jo us server ki taraf ishara kare (ports 80 aur 443 khule).

```
git clone <aap ka repo>  jobbot   # ya folder copy karein (data/ aur .venv ke baghair)
cd jobbot
JOBBOT_DOMAIN=jobs.aap-ka-domain.com docker compose up -d --build
```

Phir `https://jobs.aap-ka-domain.com` kholein. **Jo pehla account banta hai woh admin hota hai**: foran apna bana lein.

Ek saath zyada bots: `JOBBOT_MAX_BOTS=5 JOBBOT_DOMAIN=... docker compose up -d`

Purana data le jana: is PC ka `data/` folder server par `jobbot/data/` mein copy karein (pehle yahan dashboard band karein). LinkedIn ka login dobara karna parega.

## Admin ("Users" tab)

- Accounts ki list: kab bana, aakhri login, kitni applications, bot chal raha hai ya nahi.
- **password link**: us shakhs ke liye ek dafa chalne wala link; admin ko password kabhi nazar nahi aata.
- **switch off**: login band aur bot ruk jata hai. **delete**: account aur us ka sara data (e-mail likh kar tasdeeq).
- "Anybody ... may create an account" OFF karein to sirf aap ke banaye hue accounts.
- Mail server bharein to login page par "Forgot password?" e-mail se link bhejta hai (link 1 ghanta chalta hai).

## Hifazat jo andar hai

- Password sirf hash ki shakal mein; reset link ka bhi sirf hash.
- 15 minute mein 8 ghalat password ke baad woh address ruk jata hai.
- Password badalne par baqi sab jagah se logout.
- Doosri website se aaya hua "change" request radd hota hai.
- Har user sirf apna data, apna bot aur apni Browser window dekhta hai.

## Settings (environment)

| Naam | Matlab |
|---|---|
| `JOBBOT_HOST`, `JOBBOT_PORT` | kis address par sune (Docker mein `0.0.0.0:5005`) |
| `JOBBOT_HTTPS=1` | login cookie sirf https par |
| `JOBBOT_PROXY=1` | aage nginx / Caddy hai |
| `JOBBOT_REMOTE_VIEW=1` | bot ki window site ke andar dikhe |
| `JOBBOT_MAX_BOTS` | ek saath kitne bots (default 3) |
| `JOBBOT_DATA` | data ka folder |

## Kya test hua, kya nahi

Test hua (is PC par): accounts, password reset, admin, do users ke bots ek saath, Browser tab (tasveer, click, typing, doosra user kuch nahi dekh sakta), server mode (waitress).
**Test nahi hua:** Docker image ka build aur asli server par chalna (is PC par Docker band tha), aur LinkedIn ka server IP par rawaiya.
