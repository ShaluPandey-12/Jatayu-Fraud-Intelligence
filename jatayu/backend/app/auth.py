"""Phone + OTP login, JWT sessions with hard expiry AND idle timeout, manager/employee roles.

OTP delivery: with OTP_DEMO_MODE=true the code is returned to the UI and printed in the server log (no SMS
provider needed for the demo). With Twilio credentials set and OTP_DEMO_MODE=false the code is sent by SMS.
"""
import hashlib
import hmac
import re
import secrets
import time
import uuid
from datetime import datetime

import httpx
import jwt
from fastapi import Depends, Header, HTTPException

from .config import (EMPLOYEES, IDLE_MINUTES as DEFAULT_IDLE_MINUTES, JWT_SECRET, MANAGER_NAME, MANAGER_PHONE, OTP_DEMO_MODE,
                     OTP_MAX_ATTEMPTS, OTP_RESEND_SECONDS, OTP_TTL_SECONDS, SESSION_MINUTES, SMS_COUNTRY_CODE,
                     TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM)
from .db import fetch_one, run

ALGO = "HS256"


def norm_phone(p):
    digits = re.sub(r"\D", "", p or "")
    return digits[-10:] if len(digits) >= 10 else digits


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def seed_users():
    """Create the single manager + demo employees from the environment (idempotent)."""
    mgr = norm_phone(MANAGER_PHONE)
    run("INSERT OR IGNORE INTO users(phone,name,role,active,created_at) VALUES(?,?,?,1,?)",
        (mgr, MANAGER_NAME, "manager", now_iso()))
    for item in [x for x in EMPLOYEES.split(",") if x.strip()]:
        phone, _, name = item.partition(":")
        p = norm_phone(phone)
        if p and p != mgr:
            run("INSERT OR IGNORE INTO users(phone,name,role,active,created_at) VALUES(?,?,?,1,?)",
                (p, name.strip() or f"Employee {p[-4:]}", "employee", now_iso()))


def _hash(phone, code):
    return hashlib.sha256(f"{JWT_SECRET}:{phone}:{code}".encode()).hexdigest()


def send_sms(phone, code):
    msg = f"Your Jatayu verification code is {code}. It expires in {OTP_TTL_SECONDS // 60} minutes."
    if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM:
        try:  # not exercised in the demo build: needs real Twilio credentials
            r = httpx.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json",
                auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN), timeout=10,
                data={"To": f"{SMS_COUNTRY_CODE}{phone}", "From": TWILIO_FROM, "Body": msg})
            r.raise_for_status()
            return True
        except Exception as e:  # noqa: BLE001
            print(f"[otp] Twilio send failed: {e}")
            return False
    print(f"[otp] (demo, no SMS provider) code for {phone}: {code}")
    return True


def request_otp(phone):
    phone = norm_phone(phone)
    if len(phone) != 10:
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    user = fetch_one("SELECT * FROM users WHERE phone=? AND active=1", (phone,))
    if not user:
        if OTP_DEMO_MODE:
            raise HTTPException(403, "This number is not authorised for this bank workspace")
        return {"sent": True, "ttl": OTP_TTL_SECONDS}  # do not reveal which numbers exist
    row = fetch_one("SELECT last_sent FROM otps WHERE phone=?", (phone,))
    if row and time.time() - (row["last_sent"] or 0) < OTP_RESEND_SECONDS:
        wait = int(OTP_RESEND_SECONDS - (time.time() - row["last_sent"]))
        raise HTTPException(429, f"Please wait {wait}s before requesting another code")
    code = f"{secrets.randbelow(10 ** 6):06d}"
    run("INSERT INTO otps(phone,code_hash,expires_at,attempts,last_sent) VALUES(?,?,?,?,?) "
        "ON CONFLICT(phone) DO UPDATE SET code_hash=excluded.code_hash, expires_at=excluded.expires_at, "
        "attempts=0, last_sent=excluded.last_sent",
        (phone, _hash(phone, code), time.time() + OTP_TTL_SECONDS, 0, time.time()))
    if not send_sms(phone, code):
        raise HTTPException(502, "Could not send the SMS. Try again shortly.")
    audit(phone, user["role"], "otp_requested", phone, "")
    return {"sent": True, "ttl": OTP_TTL_SECONDS, "demo_otp": code if OTP_DEMO_MODE else None,
            "name": user["name"] if OTP_DEMO_MODE else None}


def verify_otp(phone, code):
    phone = norm_phone(phone)
    code = re.sub(r"\D", "", code or "")
    row = fetch_one("SELECT * FROM otps WHERE phone=?", (phone,))
    user = fetch_one("SELECT * FROM users WHERE phone=? AND active=1", (phone,))
    if not row or not user:
        raise HTTPException(400, "Request a new code first")
    if row["attempts"] >= OTP_MAX_ATTEMPTS:
        raise HTTPException(429, "Too many wrong attempts. Request a new code.")
    if time.time() > row["expires_at"]:
        raise HTTPException(400, "Code expired. Request a new one.")
    if not hmac.compare_digest(row["code_hash"], _hash(phone, code)):
        run("UPDATE otps SET attempts=attempts+1 WHERE phone=?", (phone,))
        audit(phone, user["role"], "login_failed", phone, "wrong otp")
        raise HTTPException(400, "Incorrect code")
    run("DELETE FROM otps WHERE phone=?", (phone,))
    return _create_session(user)


def _create_session(user):
    sid = uuid.uuid4().hex
    now = time.time()
    exp = now + SESSION_MINUTES * 60
    run("INSERT INTO sessions(sid,phone,role,created_at,last_seen,expires_at,revoked) VALUES(?,?,?,?,?,?,0)",
        (sid, user["phone"], user["role"], now, now, exp))
    token = jwt.encode({"sid": sid, "sub": user["phone"], "role": user["role"], "exp": int(exp)},
                       JWT_SECRET, algorithm=ALGO)
    audit(user["phone"], user["role"], "login", user["phone"], "")
    return {"token": token, "role": user["role"], "name": user["name"], "phone": user["phone"],
            "expires_in": int(SESSION_MINUTES * 60), "idle_timeout": int(idle_minutes() * 60)}


def idle_minutes():
    """Idle limit: the manager can change it in Security settings (stored in the DB); the env value is the default."""
    from .db import get_setting
    try:
        return float(get_setting("idle_minutes", DEFAULT_IDLE_MINUTES))
    except (TypeError, ValueError):
        return DEFAULT_IDLE_MINUTES


def _revoke(sid):
    run("UPDATE sessions SET revoked=1 WHERE sid=?", (sid,))


def current_user(authorization: str = Header(None), x_background: str = Header(None)):
    """Background polling (X-Background: 1) is validated but does not count as user activity."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Not authenticated")
    token = authorization.split(" ", 1)[1].strip()
    try:
        data = jwt.decode(token, JWT_SECRET, algorithms=[ALGO])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Session expired. Please sign in again.")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid session")
    s = fetch_one("SELECT * FROM sessions WHERE sid=?", (data.get("sid"),))
    if not s or s["revoked"]:
        raise HTTPException(401, "Session ended. Please sign in again.")
    now = time.time()
    if now > s["expires_at"]:
        _revoke(s["sid"])
        raise HTTPException(401, "Session expired. Please sign in again.")
    if now - s["last_seen"] > idle_minutes() * 60:
        _revoke(s["sid"])
        raise HTTPException(401, "Signed out after inactivity.")
    if not x_background:
        run("UPDATE sessions SET last_seen=? WHERE sid=?", (now, s["sid"]))
    user = fetch_one("SELECT * FROM users WHERE phone=? AND active=1", (s["phone"],))
    if not user:
        raise HTTPException(401, "Account disabled")
    return {"phone": user["phone"], "name": user["name"], "role": user["role"], "sid": s["sid"],
            "expires_at": s["expires_at"]}


def require_manager(user=Depends(current_user)):
    if user["role"] != "manager":
        raise HTTPException(403, "Only the bank manager can access this")
    return user


def logout(user):
    _revoke(user["sid"])
    audit(user["phone"], user["role"], "logout", user["phone"], "")


def audit(actor, role, action, target="", detail=""):
    run("INSERT INTO audit_log(ts,actor,role,action,target,detail) VALUES(?,?,?,?,?,?)",
        (now_iso(), actor, role, action, target, str(detail)[:500]))
