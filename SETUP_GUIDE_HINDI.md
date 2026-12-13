# 📡 Algo Lab Screener – Mobile par signal (Telegram) – Setup Guide

Ye screener GitHub ke free server par chalega. Market ke time har 15 minute me aapke saare stocks
ko 15 min / 1 ghanta / Daily par aapke Algo Lab ke niyam se check karega aur naya
BUY / SELL / EXIT aate hi **Telegram par message** bhejega. Laptop ki zaroorat nahi.

---------------------------------------------------------------------------------------------------
## STEP 1 – Telegram bot banao (5 minute, phone par)
1. Telegram kholo, search karo **@BotFather** → Start.
2. Likho `/newbot` → bot ka naam do (jaise *Mera Algo Scanner*) → username do (jaise *mera_algo_scan_bot*, "bot" se khatam ho).
3. BotFather ek **token** dega (jaise `123456:ABC...`). Isse kahin note kar lo – ye aapka **TELEGRAM_TOKEN** hai. Kisi ko mat bhejna.
4. Apne naye bot ko khol kar **Start** dabao aur koi bhi message bhejo (jaise "hi").
5. Search karo **@userinfobot** → Start. Wo aapka **Id** (number) batayega – ye aapka **TELEGRAM_CHAT_ID** hai.

## STEP 2 – GitHub account aur repository (10 minute)
1. https://github.com par free account banao (agar nahi hai).
2. Upar **+** → **New repository** → naam: `algo-screener` → **Public** chuno → **Create repository**.
   - Public isliye ki GitHub public repo par server ka time free/unlimited deta hai.
     Aapke password/keys **Secrets** me rahenge jo kisi ko nahi dikhte. Code public rahega.
   - Private chahiye to bhi chalega, lekin free time (2,000 minute/mahina) jaldi khatam ho sakta hai.
3. Repository page par **"uploading an existing file"** link → is zip ke saare files aur folders
   (`screener.py`, `config.yaml`, `symbols.txt`, `requirements.txt`, `fyers_login.py`, `state/`, `.github/`) drag karke daalo → **Commit changes**.
   - ⚠️ `.github` folder chhupa (hidden) ho sakta hai. Agar upload na ho to GitHub par **Add file → Create new file**,
     naam likho `.github/workflows/screener.yml` aur zip wali `screener.yml` ka text paste karo.

## STEP 3 – Secrets daalo (keys yahan, kahin aur nahi)
Repository → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:

| Naam | Value |
|---|---|
| `TELEGRAM_TOKEN` | Step 1 ka token |
| `TELEGRAM_CHAT_ID` | Step 1 ka Id number |

**Sirf Fyers data use karna ho to (MCX Gold/Silver ke liye zaroori):** ye 6 secrets bhi daalo –
`FYERS_ID`, `FYERS_PIN`, `FYERS_TOTP_KEY`, `FYERS_APP_ID`, `FYERS_SECRET`, `FYERS_REDIRECT`
(Fyers API dashboard me app banao; Fyers me "External 2FA TOTP" enable karke uska secret key `FYERS_TOTP_KEY` me daalo.)
Phir `config.yaml` me `data_source: fyers` kar do. ⚠️ Ye keys kabhi chat/WhatsApp me mat bhejna.

## STEP 4 – Chalu karo
1. Repository → **Actions** tab → agar poochhe to **"I understand… enable"** dabao.
2. Left me **Algo Lab Screener** → **Run workflow** → **Run workflow** (pehla test).
3. 2–4 minute me hara ✅ aana chahiye aur Telegram par message aayega (agar koi signal hai).
4. Ab ye **Somvar–Shukravar, 9:16 AM se raat 11:46 PM tak har 15 minute** apne-aap chalega.

---------------------------------------------------------------------------------------------------
## Settings kaise badlein (GitHub website ya mobile app se, file kholo → ✏️ edit → Commit)
- **`symbols.txt`** – ek line me ek symbol: `NSE:SBIN`, `MCX:GOLD1!` (MCX sirf `fyers` data par).
  Koi limit nahi – 89, 200, 500 jitne chahiye.
- **`config.yaml`** – bilkul TradingView Algo Lab jaisi settings:
  - `chart_timeframes: ["15", "60", "D"]`
  - har module ka `role` (Off / Entry / Exit / Entry + Exit), `tf` ("" = chart ka TF, "D", "W"), lengths, levels
  - `direction`, `entry_logic`, `exit_logic`, `wait_fresh`, `sl_pct`, `tp_pct`, `trail_pct`
  - Default = aapka **Final-4** (RSI 4 W 10/44/18, EMA 4 D 1/25, Flow W 15/0.3/0.3/0.8, Engine W 1), Direction Both.

### ⚠️ Zaroori samajh
- Final-4 ke saare modules **Weekly/Daily** ke hain, isliye 15 min aur 1 ghante par signal bhi wahi aayega jo
  Daily/Weekly badalne par aata hai (din ki pehli candle par). **Din ke andar jaldi signal** chahiye to
  `config.yaml` me modules ka `tf: ""` kar do – tab wo 15 min / 1 ghante ki apni candle par chalenge
  (lekin in settings ka 15 min / 1 ghante par backtest nahi hua hai).
- Message ka matlab: **signal candle CLOSE par bana**, entry **agli candle ke open** par (TradingView strategy jaisa).
- Roz **3:40 PM** ke baad ek list aayegi: kis stock me kis timeframe par position chalu hai.
- GitHub ka schedule kabhi-kabhi 5–15 minute late chalta hai – bilkul exact second par nahi.
- Yahoo data free hai par kabhi-kabhi kuch stock miss ho sakte hain; wo "Data nahi mila" me dikhenge.

## Test (laptop par, optional)
```
pip install -r requirements.txt
python screener.py --dry        # Telegram nahi bhejega, screen par dikhayega
```
