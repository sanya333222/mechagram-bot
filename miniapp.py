import os, json, hmac, hashlib, time, sqlite3, uuid, math, asyncio
from urllib.parse import parse_qsl
from pathlib import Path

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
BOT_API_BASE = os.environ.get("BOT_API_BASE", "https://mechagram.dev").rstrip("/")
DB_PATH = os.environ.get("DB_PATH", "bot.db")
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "1780292212,1780293850").split(",") if x.strip().isdigit()}
BOT_OWNER_ID = int(os.environ.get("BOT_OWNER_ID", "1780293850"))
APP_DIR = Path(__file__).resolve().parent
WITHDRAW_LOCK = asyncio.Lock()

if not BOT_TOKEN:
    raise RuntimeError("Set BOT_TOKEN in environment before starting the Mini App")

app = FastAPI(title="CASINO BOT Mini App", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

def db():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""CREATE TABLE IF NOT EXISTS app_crash_rounds(
        user_id INTEGER PRIMARY KEY, stake INTEGER NOT NULL, crash_at REAL NOT NULL,
        started_at REAL NOT NULL, status TEXT NOT NULL, payout INTEGER DEFAULT 0,
        multiplier REAL DEFAULT 1.0
    )""")
    con.commit()
    return con

def verify_init_data(init_data: str) -> dict:
    if not init_data:
        raise HTTPException(401, "Открой приложение из Telegram")
    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = values.pop("hash", None)
    if not received_hash:
        raise HTTPException(401, "Нет подписи Telegram")
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        raise HTTPException(401, "Неверная подпись Telegram")
    try:
        auth_date = int(values.get("auth_date", "0"))
        if time.time() - auth_date > 86400 or auth_date > time.time() + 60:
            raise ValueError()
        user = json.loads(values["user"])
        uid = int(user["id"])
    except Exception:
        raise HTTPException(401, "Сессия Telegram устарела")
    return {"id": uid, "first_name": user.get("first_name", ""), "username": user.get("username", "")}

async def current_user(authorization: str | None):
    if not authorization or not authorization.startswith("tma "):
        raise HTTPException(401, "Нет авторизации Telegram")
    return verify_init_data(authorization[4:])

async def bot_api(method: str, payload: dict):
    timeout = httpx.Timeout(20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            r = await client.post(f"{BOT_API_BASE}/bot{BOT_TOKEN}/{method}", json=payload)
            data = r.json()
        except Exception:
            raise HTTPException(502, "Не удалось связаться с Bot API")
    if not data.get("ok"):
        raise HTTPException(400, data.get("description", "Ошибка Bot API"))
    return data.get("result")

def user_row(uid):
    con = db()
    try:
        row = con.execute("SELECT id, username, balance, banned FROM users WHERE id=?", (uid,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()

def is_admin(uid):
    if uid in ADMIN_IDS:
        return True
    con = db()
    try:
        return con.execute("SELECT 1 FROM admins WHERE user_id=?", (uid,)).fetchone() is not None
    finally:
        con.close()

def growth(seconds):
    return round(1 + 0.15 * seconds + 0.02 * seconds * seconds, 2)

def settle_if_crashed(con, uid, now):
    row = con.execute("SELECT * FROM app_crash_rounds WHERE user_id=?", (uid,)).fetchone()
    if not row or row["status"] != "active":
        return dict(row) if row else None
    elapsed = max(0.0, now - row["started_at"])
    mult = growth(elapsed)
    if mult >= row["crash_at"]:
        con.execute("UPDATE app_crash_rounds SET status='lost', multiplier=? WHERE user_id=? AND status='active'",
                    (row["crash_at"], uid))
        row = con.execute("SELECT * FROM app_crash_rounds WHERE user_id=?", (uid,)).fetchone()
    return dict(row)

@app.get("/")
async def index():
    return FileResponse(APP_DIR / "static" / "index.html")

@app.get("/api/me")
async def me(authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    row = user_row(who["id"])
    if not row:
        raise HTTPException(404, "Сначала отправь боту /start")
    if row["banned"]:
        raise HTTPException(403, "Аккаунт заблокирован")
    con = db()
    try:
        refs = con.execute("SELECT COUNT(*) FROM users WHERE ref_by=?", (who["id"],)).fetchone()[0]
        inv = con.execute("SELECT COUNT(*) FROM inventory WHERE user_id=? AND qty>0", (who["id"],)).fetchone()[0]
    finally:
        con.close()
    return {"user": who, "balance": row["balance"], "referrals": refs, "inventory_types": inv,
            "is_admin": is_admin(who["id"])}

class Topup(BaseModel):
    amount: int = Field(ge=1, le=100000)

@app.post("/api/topup")
async def topup(body: Topup, authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    row = user_row(who["id"])
    if not row or row["banned"]:
        raise HTTPException(403, "Пользователь не найден или заблокирован")
    payload = f"app_{who['id']}_{uuid.uuid4().hex[:20]}"
    con = db()
    try:
        con.execute("INSERT INTO payments(payload,user_id,amount,status,charge_id,created) VALUES(?,?,?,'created',NULL,?)",
                    (payload, who["id"], body.amount, time.time()))
        con.commit()
    finally:
        con.close()
    link = await bot_api("createInvoiceLink", {
        "title": f"Пополнение {body.amount} ⭐",
        "description": "Игровой баланс CASINO BOT",
        "payload": payload, "currency": "XTR",
        "prices": [{"label": "Игровой баланс", "amount": body.amount}]
    })
    return {"invoice_link": link}

class Bet(BaseModel):
    amount: int = Field(ge=1, le=100000)

@app.post("/api/crash/start")
async def crash_start(body: Bet, authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    uid = who["id"]
    con = db()
    try:
        con.execute("BEGIN IMMEDIATE")
        user = con.execute("SELECT balance,banned FROM users WHERE id=?", (uid,)).fetchone()
        if not user or user["banned"]:
            raise HTTPException(403, "Аккаунт недоступен")
        old = con.execute("SELECT status FROM app_crash_rounds WHERE user_id=?", (uid,)).fetchone()
        if old and old["status"] == "active":
            raise HTTPException(409, "У тебя уже идёт раунд")
        if user["balance"] < body.amount:
            raise HTTPException(400, "Недостаточно звёзд")
        now = time.time()
        # Сервер сам выбирает точку краха; клиент не может её изменить.
        crash_at = max(1.0, round(0.93 / (1.0 - __import__("random").random()), 2))
        con.execute("UPDATE users SET balance=balance-? WHERE id=?", (body.amount, uid))
        con.execute("""INSERT INTO app_crash_rounds(user_id,stake,crash_at,started_at,status,payout,multiplier)
                       VALUES(?,?,?,?, 'active',0,1.0)
                       ON CONFLICT(user_id) DO UPDATE SET stake=excluded.stake,crash_at=excluded.crash_at,
                       started_at=excluded.started_at,status='active',payout=0,multiplier=1.0""",
                    (uid, body.amount, crash_at, now))
        con.commit()
        return {"status": "active", "stake": body.amount, "started_at": now, "balance": user["balance"]-body.amount}
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

@app.get("/api/crash/state")
async def crash_state(authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    con = db()
    try:
        con.execute("BEGIN IMMEDIATE")
        row = settle_if_crashed(con, who["id"], time.time())
        con.commit()
        bal = con.execute("SELECT balance FROM users WHERE id=?", (who["id"],)).fetchone()
        if not row:
            return {"status": "idle", "balance": bal["balance"] if bal else 0}
        elapsed = max(0.0, time.time() - row["started_at"])
        mult = min(row["crash_at"], growth(elapsed))
        return {"status": row["status"], "stake": row["stake"], "multiplier": mult,
                "payout": row["payout"], "balance": bal["balance"] if bal else 0}
    finally:
        con.close()

@app.post("/api/crash/cashout")
async def crash_cashout(authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    uid = who["id"]
    con = db()
    try:
        con.execute("BEGIN IMMEDIATE")
        row = settle_if_crashed(con, uid, time.time())
        if not row or row["status"] != "active":
            con.commit()
            return {"status": "lost", "balance": (con.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone() or {"balance": 0})["balance"]}
        mult = growth(max(0.0, time.time() - row["started_at"]))
        if mult >= row["crash_at"]:
            con.execute("UPDATE app_crash_rounds SET status='lost',multiplier=? WHERE user_id=?", (row["crash_at"], uid))
            con.commit()
            return {"status": "lost"}
        payout = int(row["stake"] * mult)
        con.execute("UPDATE users SET balance=balance+? WHERE id=?", (payout, uid))
        con.execute("UPDATE app_crash_rounds SET status='won',multiplier=?,payout=? WHERE user_id=? AND status='active'",
                    (mult, payout, uid))
        con.commit()
        balance = con.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone()["balance"]
        return {"status": "won", "multiplier": mult, "payout": payout, "balance": balance}
    finally:
        con.close()

@app.get("/api/admin")
async def admin_data(authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    if not is_admin(who["id"]):
        raise HTTPException(403, "Нет доступа")
    con = db()
    try:
        users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        balance = con.execute("SELECT COALESCE(SUM(balance),0) FROM users").fetchone()[0]
        payments = con.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE status='paid'").fetchone()[0]
        recent = con.execute("SELECT user_id,amount,status,created FROM payments ORDER BY created DESC LIMIT 8").fetchall()
        setting = con.execute("SELECT value FROM settings WHERE key='auto_withdraw_v2'").fetchone()
    finally:
        con.close()
    stars = await bot_api("getMyStarBalance", {})
    return {"users": users, "player_balances": balance, "paid_total": payments,
            "bot_stars": stars.get("amount", 0), "auto_withdraw": bool(setting and setting["value"] == "1"),
            "recent": [dict(x) for x in recent], "can_withdraw": who["id"] in ADMIN_IDS}

class AutoWithdraw(BaseModel):
    enabled: bool

@app.post("/api/admin/auto-withdraw")
async def set_auto_withdraw(body: AutoWithdraw, authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    if who["id"] not in ADMIN_IDS:
        raise HTTPException(403, "Только главный администратор")
    con = db()
    try:
        con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('auto_withdraw_v2',?)",
                    ("1" if body.enabled else "0",))
        con.commit()
    finally:
        con.close()
    return {"enabled": body.enabled}

@app.post("/api/admin/withdraw")
async def withdraw(authorization: str | None = Header(default=None)):
    who = await current_user(authorization)
    if who["id"] not in ADMIN_IDS:
        raise HTTPException(403, "Только главный администратор")
    async with WITHDRAW_LOCK:
        con = db()
        try:
            con.execute("BEGIN IMMEDIATE")
            pending = con.execute("SELECT value FROM settings WHERE key='withdraw_pending'").fetchone()
            if pending and pending["value"]:
                request_id, amount = pending["value"].split(":")
                amount = int(amount)
            else:
                con.commit()
                stars = await bot_api("getMyStarBalance", {})
                amount = int(stars.get("amount", 0))
                if amount <= 0:
                    return {"message": "На балансе бота нет звёзд"}
                request_id = "miniapp-withdraw-" + uuid.uuid4().hex
                con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('withdraw_pending',?)",
                            (f"{request_id}:{amount}",))
                con.commit()
        finally:
            con.close()
        result = await bot_api("withdrawStarBalance", {"amount": amount, "request_id": request_id})
        owner = result.get("owner_user_id")
        con = db()
        try:
            con.execute("DELETE FROM settings WHERE key='withdraw_pending'")
            if owner != BOT_OWNER_ID:
                con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('auto_withdraw_v2','0')")
            con.commit()
        finally:
            con.close()
        return {"message": f"Выведено {amount} ⭐ на баланс владельца бота (ID {owner}).",
                "owner_user_id": owner, "amount": amount, "configured_owner_id": BOT_OWNER_ID}
