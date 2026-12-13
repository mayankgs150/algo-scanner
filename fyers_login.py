"""
Fyers ka roz ka access token apne-aap banana (TOTP se).  Saari keys GitHub "Secrets" me rakhni hain,
code me ya chat me KABHI nahi.  Zaroori secrets:
  FYERS_ID        (aapka Fyers client id, jaise XY12345)
  FYERS_PIN       (4 digit PIN)
  FYERS_TOTP_KEY  (Fyers me External 2FA TOTP enable karte waqt mila secret key)
  FYERS_APP_ID    (API app id, jaise ABCD1234-100)
  FYERS_SECRET    (API app secret)
  FYERS_REDIRECT  (app ka redirect URL, jaise https://trade.fyers.in/api-login/redirect-uri/index.html)
Note: ye Fyers ke login steps ko automate karta hai; Fyers kabhi apna login badle to ise update karna padega.
"""
import os, time, base64, requests, pyotp
from urllib.parse import urlparse, parse_qs

def _b64(s): return base64.b64encode(str(s).encode()).decode()

def _need(r, key, step):
    if not isinstance(r, dict) or (key not in r and key not in (r.get("data") or {})):
        msg = r.get("message") if isinstance(r, dict) else str(r)
        raise RuntimeError(f"Fyers login step '{step}' fail: {msg}")
    return r

def get_access_token():
    if os.environ.get("FYERS_ACCESS_TOKEN"):
        return os.environ["FYERS_ACCESS_TOKEN"]
    fy_id, pin = os.environ["FYERS_ID"], os.environ["FYERS_PIN"]
    totp_key, app_id = os.environ["FYERS_TOTP_KEY"], os.environ["FYERS_APP_ID"]
    secret, redirect = os.environ["FYERS_SECRET"], os.environ["FYERS_REDIRECT"]
    s = requests.Session()
    r1 = _need(s.post("https://api-t2.fyers.in/vagator/v2/send_login_otp_v2", json={"fy_id": _b64(fy_id), "app_id": "2"}).json(), "request_key", "1-client id (FYERS_ID)")
    totp = pyotp.TOTP(totp_key.replace(" ", "").upper())
    # Code ke 30 sec me se kam se kam 8 sec bache hon; warna agla code aane do
    left = 30 - (time.time() % 30)
    if left < 8: time.sleep(left + 1)
    r2 = None
    for attempt in range(3):
        code = totp.now()
        r2 = s.post("https://api-t2.fyers.in/vagator/v2/verify_otp",
                    json={"request_key": r1["request_key"], "otp": code}).json()
        if r2.get("request_key"): break
        # Galat bataya: shayad ye code pehle use ho chuka. Agla 30-sec code aane tak ruko, naya request_key lo
        time.sleep(30 - (time.time() % 30) + 2)
        r1 = _need(s.post("https://api-t2.fyers.in/vagator/v2/send_login_otp_v2", json={"fy_id": _b64(fy_id), "app_id": "2"}).json(), "request_key", "1-client id (FYERS_ID)")
    r2 = _need(r2, "request_key", "2-TOTP (FYERS_TOTP_KEY)")
    r3 = _need(s.post("https://api-t2.fyers.in/vagator/v2/verify_pin_v2",
                json={"request_key": r2["request_key"], "identity_type": "pin", "identifier": _b64(pin)}).json(), "access_token", "3-PIN (FYERS_PIN)")
    bearer = r3["data"]["access_token"]
    app_short = app_id.split("-")[0]
    r4 = s.post("https://api-t1.fyers.in/api/v3/token", headers={"authorization": f"Bearer {bearer}"},
                json={"fyers_id": fy_id, "app_id": app_short, "redirect_uri": redirect, "appType": "100",
                      "code_challenge": "", "state": "None", "scope": "", "nonce": "", "response_type": "code",
                      "create_cookie": True}).json()
    url = r4.get("Url") or (r4.get("data") or {}).get("url", "")
    q = parse_qs(urlparse(url).query)
    if "auth_code" not in q:
        raise RuntimeError(f"Fyers login step '4-app (FYERS_APP_ID / FYERS_REDIRECT)' fail: {r4.get('message', str(r4)[:150])}")
    auth_code = q["auth_code"][0]
    from fyers_apiv3 import fyersModel
    sess = fyersModel.SessionModel(client_id=app_id, secret_key=secret, redirect_uri=redirect,
                                   response_type="code", grant_type="authorization_code")
    sess.set_token(auth_code)
    tok = sess.generate_token()
    if "access_token" not in tok:
        raise RuntimeError(f"Fyers login step '5-token (FYERS_SECRET / FYERS_REDIRECT)' fail: {tok.get('message', str(tok)[:150])}")
    return tok["access_token"]
