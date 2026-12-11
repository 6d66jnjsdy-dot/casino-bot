import discord, random, json, os, asyncio, io, signal, math, time, base64, re, datetime, sys
from discord.ext import commands, tasks
from core import *
# ================= TEAM MISSIONS =================
# Everything you may want to edit is in this top block (prices, rewards, limits).
TM_MAX = 10                                   # max members per team
TM_COLOR = 0x2ECC71                           # default team colour
MONTH_PRIZES = (25_000_000, 15_000_000, 8_000_000)   # cash for EACH member of the top 3 teams, paid on the 1st of the month
CHAL_PTS, CHAL_CASH = 250, 5_000_000          # weekly challenge reward: points to the team + cash to every member who helped

# id, kind, game, target, text, cash, team points, extra (luck/boost, value, minutes)
POOL = [
    ("play",  "play",  "",            10,        "שחק {n} משחקים",                     300_000, 10, None),
    ("win",   "win",   "",            5,         "נצח {n} משחקים",                     600_000, 15, ("boost", 10, 15)),
    ("bet",   "bet",   "",            5_000_000, "הימר בסך הכל {n}",                   500_000, 15, None),
    ("profit","profit","",            3_000_000, "הרוויח {n} רווח נקי",                1_000_000, 20, ("luck", 1.5, 20)),
    ("mines", "gplay", "mines",       4,         "שחק {n} משחקי Mines",                400_000, 10, None),
    ("bj",    "gwin",  "blackjack",   3,         "נצח {n} משחקי בלאק ג'ק",             700_000, 15, None),
    ("slots", "gplay", "slots",       8,         "סובב את הסלוטס {n} פעמים",           400_000, 10, None),
    ("rl",    "gplay", "roulette",    3,         "שחק {n} סיבובי רולטה",               400_000, 10, None),
    ("poker", "gplay", "poker",       2,         "שחק {n} משחקי פוקר",                 500_000, 12, ("boost", 10, 15)),
    ("mt",    "gplay", "money tower", 3,         "שחק {n} פעמים במגדל הכסף",           500_000, 12, None),
    ("gm",    "gplay", "gm",          3,         "שחק {n} משחקי Gold Mines",           500_000, 12, None),
    ("cf",    "gwin",  "chicken fight", 3,       "נצח {n} קרבות תרנגולים",             500_000, 12, None),
    ("work",  "work",  "",            3,         "עבוד {n} פעמים",                     300_000, 8, None),
    ("crime", "crime", "",            2,         "בצע {n} פשעים",                      400_000, 10, None),
    ("rob",   "rob",   "",            1,         "שדוד שחקן בהצלחה",                   800_000, 15, ("luck", 1.5, 15)),
]

# key, emoji, name, description, price (team points)
SHOP = [
    ("luck",   "🍀", "מזל קבוצתי",   "מזל x1.5 לכל החברים ל-30 דקות",          150),
    ("boost",  "📈", "רווח מוגבר",   "+10% על כל ניצחון, 30 דקות",             200),
    ("sboost", "⚡", "סופר בוסט",    "+25% על כל ניצחון, 15 דקות",             350),
    ("cb",     "🛡️", "ביטוח הפסדים", "מחזיר 15% מכל הפסד, 30 דקות",            150),
    ("grant",  "💰", "מענק קבוצתי",  "3,000,000 מזומן לכל חבר בקבוצה",         400),
]
GRANT_CASH = 3_000_000

CHALS = [
    ("twin", 60,          "לנצח יחד {n} משחקים"),
    ("tbet", 300_000_000, "להמר יחד {n} בסך הכל"),
    ("tmis", 15,          "להשלים יחד {n} משימות יומיות"),
]

# ---------- data ----------
def tm():
    T = DB.setdefault("tm", {})
    for k, v in (("teams", {}), ("ut", {}), ("prog", {}), ("done", {}), ("hist", {}), ("pers", {}), ("cfg", {}), ("n", 0)):
        T.setdefault(k, v)
    return T

def hist(uid, text):
    h = tm()["hist"].setdefault(str(uid), [])
    h.append(f"<t:{int(time.time())}:d> {text}")
    del h[:-30]

def pick_missions():
    cfg = tm()["cfg"]
    pool = [p for p in POOL if cfg.get(p[0], {}).get("on", True)]
    out = []
    for pid, k, g, n, txt, cash, pts, x in random.sample(pool, min(len(pool), random.randint(5, 7))):
        c = cfg.get(pid, {})
        out.append({"id": pid, "k": k, "g": g, "n": n, "t": txt.format(n=fmt(n)),
                    "cash": c.get("cash", cash), "pts": c.get("pts", pts), "x": x})
    return out

def pay_month(month):
    T = tm()
    rank = sorted(((tid, t) for tid, t in T["teams"].items() if t.get("mp", {}).get(month, 0) > 0),
                  key=lambda kv: kv[1]["mp"][month], reverse=True)
    for place, ((tid, t), prize) in enumerate(zip(rank, MONTH_PRIZES), 1):
        for uid in t["members"]:
            user_data(uid)["cash"] += prize
            hist(uid, f"🏆 פרס דירוג חודשי ({month}) מקום {place}: +{fmt(prize)}")

def day():
    T = tm()
    t = today_key()
    if T.get("day") != t:
        T.update(day=t, prog={}, done={}, missions=pick_missions())
        if T.get("month") != t[:7]:
            if T.get("month"):
                pay_month(T["month"])
            T["month"] = t[:7]
        save()
    return T

def chal():
    T = day()
    wk = datetime.datetime.now(LOCAL_TZ).strftime("%G-W%V")
    c = T.get("chal")
    if not c or c["week"] != wk:
        k, n, txt = CHALS[int(wk[-2:]) % len(CHALS)]
        c = T["chal"] = {"week": wk, "k": k, "n": n, "t": txt.format(n=fmt(n)), "prog": {}, "done": []}
        save()
    return c

def user_team(uid):
    T = tm()
    tid = T["ut"].get(str(uid))
    return (tid, T["teams"][tid]) if tid in T["teams"] else (None, None)

def add_points(tid, pts):
    t = tm()["teams"][tid]
    t["pts"] = t.get("pts", 0) + pts
    mp = t.setdefault("mp", {})
    mp[day()["month"]] = mp.get(day()["month"], 0) + pts

def active(rec, key):
    v = rec.get(key)
    return v[0] if v and v[1] > time.time() else 0

def perk_val(uid, key):
    T = tm()
    best = active(T["pers"].get(str(uid), {}), key)
    _, t = user_team(uid)
    return max(best, active(t.get("perks", {}), key)) if t else best

def x_text(x):
    if not x:
        return ""
    k, v, mins = x
    return f" • 🍀 מזל x{v} ל-{mins} דק׳" if k == "luck" else f" • 📈 +{v}% רווח ל-{mins} דק׳"

def rew_text(m):
    return f"💰 {fmt(m['cash'])} • ⭐ {m['pts']} נק׳{x_text(m.get('x'))}"

# ---------- tracking (auto detection) ----------
def mission_hit(m, ev, g):
    return m["k"] == ev or (m["k"] in ("gplay", "gwin") and m["k"][1:] == ev and m["g"] in g)

async def dm_done(uid, m):
    try:
        u = bot.get_user(uid) or await bot.fetch_user(uid)
        await u.send(embed=discord.Embed(title="✅ השלמת משימה!", color=GREEN,
                                         description=f"**{m['t']}**\n{rew_text(m)}\nהפרסים נכנסו אוטומטית."))
    except Exception:
        pass

def complete(uid, m):
    T = tm()
    u = str(uid)
    T["done"].setdefault(u, []).append(m["id"])
    user_data(uid)["cash"] += m["cash"]
    tid, _ = user_team(uid)
    if tid:
        add_points(tid, m["pts"])
    if m.get("x"):
        k, v, mins = m["x"]
        T["pers"].setdefault(u, {})[k] = [v, time.time() + mins * 60]
    hist(uid, f"✅ {m['t']} | +{fmt(m['cash'])} | +{m['pts']} נק׳")
    chal_add(uid, "tmis", 1)
    bg(dm_done(uid, m))

def advance(uid, ev, val, g=""):
    T = day()
    u = str(uid)
    done = T["done"].get(u, [])
    prog = T["prog"].setdefault(u, {})
    for m in T["missions"]:
        if m["id"] in done or not mission_hit(m, ev, g):
            continue
        prog[m["id"]] = prog.get(m["id"], 0) + val
        if prog[m["id"]] >= m["n"]:
            complete(uid, m)

def chal_add(uid, k, v):
    c = chal()
    tid, t = user_team(uid)
    if not t or c["k"] != k or tid in c["done"]:
        return
    p = c["prog"].setdefault(tid, {})
    p[str(uid)] = p.get(str(uid), 0) + v
    if sum(p.values()) >= c["n"]:
        c["done"].append(tid)
        add_points(tid, CHAL_PTS)
        for m in p:
            user_data(int(m))["cash"] += CHAL_CASH
            hist(m, f"⚔️ אתגר שבועי הושלם: +{fmt(CHAL_CASH)}")

def on_game(user, g, bet, net):
    uid = user.id
    if g.startswith("rob"):
        if net > 0:
            advance(uid, "rob", 1)
        return
    advance(uid, "play", 1, g)
    if net > 0:
        advance(uid, "win", 1, g)
        advance(uid, "profit", net)
        chal_add(uid, "twin", 1)
    if bet:
        advance(uid, "bet", bet)
        chal_add(uid, "tbet", bet)

def on_title(user, title):
    t = str(title).split("|")[0].strip().upper()
    if t in ("WORK", "CRIME"):
        advance(user.id, t.lower(), 1)
        save()

# ---------- hooks (no need to touch the game files) ----------
_o_log_game, _o_log_event, _o_log_money, _o_luck = log_game, log_event, log_money, luck_attempts

def _tm_log_game(user, game, bet, net, detail=None):
    r = _o_log_game(user, game, bet, net, detail)
    try:
        g = (game or "").lower()
        if not g.startswith("rob"):
            if net > 0:
                extra = int(net * perk_val(user.id, "boost") / 100)
            else:
                extra = int(-net * perk_val(user.id, "cb") / 100)
            if extra > 0:
                user_data(user.id)["bank" if g.startswith("scratch") else "cash"] += extra
        on_game(user, g, bet, net)
        save()
    except Exception as ex:
        print("tm hook failed:", repr(ex))
    return r

def _tm_log_event(user, title, *a, **k):
    r = _o_log_event(user, title, *a, **k)
    try:
        on_title(user, title)
    except Exception as ex:
        print("tm hook failed:", repr(ex))
    return r

def _tm_log_money(user, title, *a, **k):
    r = _o_log_money(user, title, *a, **k)
    try:
        on_title(user, title)
    except Exception as ex:
        print("tm hook failed:", repr(ex))
    return r

def _tm_luck(uid):
    n = _o_luck(uid)
    try:
        v = perk_val(uid, "luck")
        if v > 1:
            b = int(v)
            n = max(n, b + (1 if random.random() < v - b else 0))
    except Exception:
        pass
    return n

def _patch(name, orig, wrapper):
    if orig is None:
        return
    for m in list(sys.modules.values()):
        d = getattr(m, "__dict__", None)
        if d is not None and d.get(name) is orig:
            d[name] = wrapper
    globals()[name] = wrapper

_patch("log_game", _o_log_game, _tm_log_game)
_patch("log_event", _o_log_event, _tm_log_event)
_patch("log_money", _o_log_money, _tm_log_money)
_patch("luck_attempts", _o_luck, _tm_luck)

# ---------- helpers for the screens ----------
def emb(title, desc, color=TM_COLOR):
    return discord.Embed(title=title, description=desc, color=color)

async def eph(i, embed=None, view=None, text=None):
    kw = {"ephemeral": True}
    if embed:
        kw["embed"] = embed
    if view:
        kw["view"] = view
    if text:
        kw["content"] = text
    await i.response.send_message(**kw)

def parse_color(s, default):
    s = (s or "").strip().lstrip("#")
    try:
        v = int(s, 16) if s else default
    except ValueError:
        return None
    return v if 0 <= v <= 0xFFFFFF else None

def name_taken(name, skip=None):
    return any(t["name"].lower() == name.lower() and tid != skip for tid, t in tm()["teams"].items())

def month_rank():
    T = day()
    mo = T["month"]
    return sorted(((tid, t, t.get("mp", {}).get(mo, 0)) for tid, t in T["teams"].items()), key=lambda r: r[2], reverse=True)

def leave_team(uid):
    T = tm()
    tid, t = user_team(uid)
    if not t:
        return
    t["members"].remove(uid)
    T["ut"].pop(str(uid), None)
    if not t["members"]:
        T["teams"].pop(tid, None)
    elif t["owner"] == uid:
        t["owner"] = t["members"][0]
    save()

# ---------- screens ----------
async def h_missions(i):
    T = day()
    u = str(i.user.id)
    done, prog = T["done"].get(u, []), T["prog"].get(u, {})
    lines = []
    for m in T["missions"]:
        ok = m["id"] in done
        lines.append(f"{'✅' if ok else '🔸'} **{m['t']}**\n⠀{fmt(m['n'] if ok else min(prog.get(m['id'], 0), m['n']))}/{fmt(m['n'])} • {rew_text(m)}")
    e = emb("📋 המשימות של היום", "\n\n".join(lines))
    e.set_footer(text="המשימות מתחלפות כל יום בחצות • ההשלמה מזוהה והפרסים נכנסים אוטומטית")
    await eph(i, e)

async def h_done(i):
    T = day()
    done = T["done"].get(str(i.user.id), [])
    ms = [m for m in T["missions"] if m["id"] in done]
    desc = "\n".join(f"✅ **{m['t']}**\n⠀{rew_text(m)}" for m in ms) or "עוד לא סיימת משימות היום."
    await eph(i, emb(f"✅ סיימת היום {len(ms)}/{len(T['missions'])}", desc))

async def h_hist(i):
    h = tm()["hist"].get(str(i.user.id), [])
    await eph(i, emb("📜 היסטוריית משימות", "\n".join(reversed(h[-15:])) or "אין עדיין היסטוריה."))

async def h_top(i):
    T = day()
    lines = []
    for m in T["missions"]:
        best = max(((u, p.get(m["id"], 0)) for u, p in T["prog"].items()), key=lambda x: x[1], default=None)
        who = f"<@{best[0]}> • {fmt(min(best[1], m['n']))}/{fmt(m['n'])}" if best and best[1] > 0 else "אין עדיין מוביל"
        lines.append(f"**{m['t']}**\n🥇 {who}")
    await eph(i, emb("🥇 מובילים במשימות", "\n\n".join(lines), 0xF1C40F))

async def h_rank(i):
    rk = month_rank()
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"{medals[n] if n < 3 else f'**{n + 1}.**'} **{t['name']}** • ⭐ {pts}" for n, (tid, t, pts) in enumerate(rk[:10])]
    tid, _ = user_team(i.user.id)
    mine = next((n + 1 for n, r in enumerate(rk) if r[0] == tid), None)
    desc = "\n".join(lines) or "אין עדיין קבוצות."
    if mine:
        desc += f"\n\nהקבוצה שלך במקום **{mine}**"
    prizes = " • ".join(f"{medals[n]} {fmt(p)}" for n, p in enumerate(MONTH_PRIZES))
    e = emb("🏆 דירוג חודשי", desc, 0xF1C40F)
    e.set_footer(text=f"פרס לכל חבר ב-3 הראשונות (נשלח ב-1 בחודש): {prizes}")
    await eph(i, e)

async def h_chal(i):
    c = chal()
    tid, t = user_team(i.user.id)
    prog = sum(c["prog"].get(tid, {}).values()) if tid else 0
    st = "✅ הושלם!" if tid in c["done"] else f"{fmt(min(prog, c['n']))}/{fmt(c['n'])}"
    desc = f"האתגר השבועי: **{c['t']}**\n\n📊 ההתקדמות של הקבוצה שלך: {st if tid else 'אין לך קבוצה'}\n🎁 פרס: ⭐ {CHAL_PTS} נקודות לקבוצה + 💰 {fmt(CHAL_CASH)} לכל חבר שתרם"
    await eph(i, emb("⚔️ אתגר קבוצתי", desc, RED))

def team_embed(tid, t):
    rk = month_rank()
    place = next((n + 1 for n, r in enumerate(rk) if r[0] == tid), "-")
    perks = [f"{n} ({active(t.get('perks', {}), k)}{'x' if k == 'luck' else '%'})" for k, n in (("luck", "🍀 מזל"), ("boost", "📈 רווח"), ("cb", "🛡️ ביטוח")) if active(t.get("perks", {}), k)]
    e = emb(f"👥 {t['name']}", t.get("info") or "אין מידע על הקבוצה.", t.get("color", TM_COLOR))
    e.add_field(name="מנהל", value=f"<@{t['owner']}>", inline=True)
    e.add_field(name="נקודות", value=f"⭐ {t.get('pts', 0)}", inline=True)
    e.add_field(name="מקום החודש", value=f"#{place}", inline=True)
    e.add_field(name=f"חברים ({len(t['members'])}/{TM_MAX})", value="\n".join(f"<@{m}>" for m in t["members"]), inline=False)
    if perks:
        e.add_field(name="הטבות פעילות", value="\n".join(perks), inline=False)
    return e

async def h_team(i):
    tid, t = user_team(i.user.id)
    if not t:
        return await eph(i, emb("👥 אין לך קבוצה", "לחץ על **יצירת קבוצה**, או בקש ממנהל של קבוצה להזמין אותך.", RED))
    await eph(i, team_embed(tid, t), TeamView(i.user.id, t["owner"] == i.user.id))

async def h_create(i):
    if user_team(i.user.id)[1]:
        return await eph(i, text="אתה כבר בקבוצה. כדי ליצור חדשה צריך קודם לעזוב.")
    await i.response.send_modal(CreateModal())

async def h_invite(i):
    tid, t = user_team(i.user.id)
    if not t or t["owner"] != i.user.id:
        return await eph(i, text="רק מנהל הקבוצה יכול להזמין חברים.")
    await i.response.send_modal(InviteModal())

def shop_embed(uid):
    tid, t = user_team(uid)
    lines = [f"{em} **{name}** - ⭐ {price}\n⠀{desc}" for _, em, name, desc, price in SHOP]
    e = emb("🛒 חנות קבוצתית", "\n\n".join(lines), RED)
    e.set_footer(text=f"נקודות הקבוצה: {t.get('pts', 0)} • רק מנהל הקבוצה יכול לקנות" if t else "אין לך קבוצה")
    return e

async def h_shop(i):
    tid, t = user_team(i.user.id)
    await eph(i, shop_embed(i.user.id), ShopView(t["pts"] if t else 0) if t else None)

HANDLERS = {"missions": h_missions, "done": h_done, "hist": h_hist, "team": h_team, "create": h_create, "invite": h_invite,
            "shop": h_shop, "chal": h_chal, "rank": h_rank, "top": h_top}
S, G, R = discord.ButtonStyle.success, discord.ButtonStyle.secondary, discord.ButtonStyle.danger
PANEL = [("missions", "משימות היום", "📋", S, 0), ("done", "משימות שסיימתי", "✅", G, 0), ("hist", "היסטוריה", "📜", G, 0),
         ("team", "הקבוצה שלי", "👥", S, 1), ("create", "יצירת קבוצה", "🆕", S, 1), ("invite", "הזמנת חבר", "📩", S, 1),
         ("shop", "חנות קבוצתית", "🛒", R, 2), ("chal", "אתגר שבועי", "⚔️", R, 2), ("rank", "דירוג חודשי", "🏆", G, 2), ("top", "מובילים", "🥇", G, 2)]

class TmBtn(discord.ui.Button):
    def __init__(self, key, label, emoji, style, row):
        super().__init__(label=label, emoji=emoji, style=style, custom_id=f"tm:{key}", row=row)
        self.key = key

    async def callback(self, i):
        day()
        await HANDLERS[self.key](i)

class MainPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for p in PANEL:
            self.add_item(TmBtn(*p))

def panel_embed():
    return emb("🎯 משימות קבוצתיות", "השלם משימות יומיות, צבור נקודות לקבוצה שלך והתחרו על המקום הראשון כל חודש.\n"
               "כל לחיצה על כפתור מציגה את המידע רק לך.", TM_COLOR)

# ---------- team view, shop, modals ----------
class TeamView(discord.ui.View):
    def __init__(self, uid, is_owner):
        super().__init__(timeout=180)
        self.uid = uid
        if not is_owner:
            self.remove_item(self.settings)

    @discord.ui.button(label="הגדרות קבוצה", emoji="⚙️", style=G)
    async def settings(self, i, b):
        tid, t = user_team(i.user.id)
        if not t or t["owner"] != i.user.id:
            return await eph(i, text="רק מנהל הקבוצה יכול לשנות הגדרות.")
        await i.response.send_modal(SettingsModal(tid, t))

    @discord.ui.button(label="עזיבת קבוצה", emoji="🚪", style=R)
    async def leave(self, i, b):
        leave_team(i.user.id)
        await i.response.edit_message(embed=emb("🚪 עזבת את הקבוצה", "אפשר ליצור קבוצה חדשה או לקבל הזמנה.", RED), view=None)

class ShopBtn(discord.ui.Button):
    def __init__(self, item, pts):
        key, em, name, desc, price = item
        super().__init__(label=f"{name} · {price}", emoji=em, style=S if pts >= price else G)
        self.item = item

    async def callback(self, i):
        key, em, name, desc, price = self.item
        tid, t = user_team(i.user.id)
        if not t or t["owner"] != i.user.id:
            return await eph(i, text="רק מנהל הקבוצה יכול לקנות בחנות.")
        if t.get("pts", 0) < price:
            return await eph(i, text=f"לקבוצה אין מספיק נקודות ({t.get('pts', 0)}/{price}).")
        t["pts"] -= price
        pk = t.setdefault("perks", {})
        now = time.time()
        if key == "luck":
            pk["luck"] = [1.5, now + 1800]
        elif key == "boost":
            pk["boost"] = [10, now + 1800]
        elif key == "sboost":
            pk["boost"] = [25, now + 900]
        elif key == "cb":
            pk["cb"] = [15, now + 1800]
        elif key == "grant":
            for m in t["members"]:
                user_data(m)["cash"] += GRANT_CASH
                hist(m, f"💰 מענק קבוצתי: +{fmt(GRANT_CASH)}")
        save()
        await eph(i, emb("✅ נקנה!", f"{em} **{name}** הופעל לכל חברי הקבוצה.\nנשארו ⭐ {t['pts']} נקודות.", GREEN))

class ShopView(discord.ui.View):
    def __init__(self, pts):
        super().__init__(timeout=180)
        for item in SHOP:
            self.add_item(ShopBtn(item, pts))

class CreateModal(discord.ui.Modal, title="יצירת קבוצה"):
    name = discord.ui.TextInput(label="שם הקבוצה", max_length=20)
    color = discord.ui.TextInput(label="צבע (קוד HEX, למשל #2ECC71)", required=False, max_length=7)
    info = discord.ui.TextInput(label="מידע על הקבוצה", style=discord.TextStyle.paragraph, required=False, max_length=200)

    async def on_submit(self, i):
        T = tm()
        name = self.name.value.strip()
        col = parse_color(self.color.value, TM_COLOR)
        if user_team(i.user.id)[1]:
            return await eph(i, text="אתה כבר בקבוצה.")
        if col is None:
            return await eph(i, text="קוד צבע לא תקין. דוגמה: #2ECC71")
        if name_taken(name):
            return await eph(i, text="כבר יש קבוצה בשם הזה.")
        T["n"] += 1
        tid = str(T["n"])
        T["teams"][tid] = {"name": name, "color": col, "info": self.info.value.strip(), "owner": i.user.id,
                           "members": [i.user.id], "pts": 0, "mp": {}, "perks": {}}
        T["ut"][str(i.user.id)] = tid
        save()
        await eph(i, emb("🆕 הקבוצה נוצרה!", f"**{name}** מוכנה. אתה המנהל, ורק אתה יכול להזמין חברים.", col))

class SettingsModal(discord.ui.Modal, title="הגדרות קבוצה"):
    def __init__(self, tid, t):
        super().__init__()
        self.tid = tid
        self.name = discord.ui.TextInput(label="שם הקבוצה", default=t["name"], max_length=20)
        self.color = discord.ui.TextInput(label="צבע (קוד HEX)", default="#%06X" % t.get("color", TM_COLOR), max_length=7)
        self.info = discord.ui.TextInput(label="מידע על הקבוצה", style=discord.TextStyle.paragraph, default=t.get("info", ""), required=False, max_length=200)
        for f in (self.name, self.color, self.info):
            self.add_item(f)

    async def on_submit(self, i):
        t = tm()["teams"].get(self.tid)
        if not t or t["owner"] != i.user.id:
            return await eph(i, text="אין לך הרשאה.")
        col = parse_color(self.color.value, t.get("color", TM_COLOR))
        name = self.name.value.strip()
        if col is None:
            return await eph(i, text="קוד צבע לא תקין. דוגמה: #2ECC71")
        if name_taken(name, self.tid):
            return await eph(i, text="כבר יש קבוצה בשם הזה.")
        t.update(name=name, color=col, info=self.info.value.strip())
        save()
        await eph(i, team_embed(self.tid, t))

class InviteModal(discord.ui.Modal, title="הזמנת חבר לקבוצה"):
    who = discord.ui.TextInput(label="תייג את השחקן או כתוב מזהה (ID)", max_length=40)

    async def on_submit(self, i):
        tid, t = user_team(i.user.id)
        m = re.search(r"\d{15,20}", self.who.value)
        if not t or t["owner"] != i.user.id:
            return await eph(i, text="רק מנהל הקבוצה יכול להזמין.")
        if not m:
            return await eph(i, text="לא זיהיתי שחקן. תייג אותו או כתוב את ה-ID שלו.")
        target = int(m.group())
        if target == i.user.id or user_team(target)[1] or len(t["members"]) >= TM_MAX:
            return await eph(i, text="אי אפשר להזמין אותו (כבר בקבוצה, או שהקבוצה מלאה).")
        try:
            u = bot.get_user(target) or await bot.fetch_user(target)
            if u.bot:
                raise ValueError
            await u.send(embed=emb("📩 הזמנה לקבוצה", f"אתה מעוניין להצטרף לקבוצה **{t['name']}**?\nמזמין - **{i.user.name}**", t.get("color", TM_COLOR)),
                         view=InviteView(tid, target))
        except Exception:
            return await eph(i, text="לא הצלחתי לשלוח לו הודעה בפרטי (אולי הפרטי שלו סגור).")
        await eph(i, text=f"ההזמנה נשלחה ל-{u.name} בפרטי.")

class InviteView(discord.ui.View):
    def __init__(self, tid, target):
        super().__init__(timeout=86400)
        self.tid, self.target = tid, target

    @discord.ui.button(label="אישור", emoji="✅", style=S)
    async def yes(self, i, b):
        T = tm()
        t = T["teams"].get(self.tid)
        if i.user.id != self.target:
            return
        if not t or user_team(i.user.id)[1] or len(t["members"]) >= TM_MAX:
            return await i.response.edit_message(embed=emb("❌ ההזמנה לא תקפה", "הקבוצה לא קיימת, מלאה, או שכבר יש לך קבוצה.", RED), view=None)
        t["members"].append(i.user.id)
        T["ut"][str(i.user.id)] = self.tid
        save()
        await i.response.edit_message(embed=emb("✅ הצטרפת!", f"אתה עכשיו חלק מהקבוצה **{t['name']}**.", t.get("color", TM_COLOR)), view=None)

    @discord.ui.button(label="סירוב", emoji="❌", style=R)
    async def no(self, i, b):
        if i.user.id == self.target:
            await i.response.edit_message(embed=emb("❌ סירבת להזמנה", "אפשר להמשיך כרגיל.", RED), view=None)

# ---------- commands ----------
@commands.command(name="team", aliases=["קבוצה"])
async def team_cmd(ctx):
    day()
    await ctx.send(embed=panel_embed(), view=MainPanel())
if not bot.get_command("team"):
    bot.add_command(team_cmd)

def _slash_ok(i):
    return i.channel_id in ALLOWED_CHANNELS

@bot.tree.command(name="קבוצה", description="לוח המשימות והקבוצות")
async def s_team(i: discord.Interaction):
    if not _slash_ok(i):
        return await eph(i, text="אי אפשר להשתמש כאן.")
    day()
    await i.response.send_message(embed=panel_embed(), view=MainPanel())

@bot.tree.command(name="משימות", description="המשימות שלך להיום")
async def s_missions(i: discord.Interaction):
    if _slash_ok(i):
        await h_missions(i)

@bot.tree.command(name="חנות-קבוצתית", description="חנות ההטבות של הקבוצה")
async def s_shop(i: discord.Interaction):
    if _slash_ok(i):
        await h_shop(i)

owner_chk = commands.check(lambda ctx: ctx.author.id in OWNER_IDS)

@bot.command(name="tmlist")
@owner_chk
async def tmlist(ctx):
    cfg = tm()["cfg"]
    lines = []
    for pid, k, g, n, txt, cash, pts, x in POOL:
        c = cfg.get(pid, {})
        lines.append(f"{'🟢' if c.get('on', True) else '🔴'} `{pid}` {txt.format(n=fmt(n))} | 💰 {fmt(c.get('cash', cash))} | ⭐ {c.get('pts', pts)}")
    await reply(ctx, "\n".join(lines), BLUE)

@bot.command(name="tmset")
@owner_chk
async def tmset(ctx, pid: str, cash: str, pts: int):
    if pid not in {p[0] for p in POOL}:
        return await reply(ctx, "מזהה משימה לא קיים. `$tmlist`", RED)
    amt = parse_amount(cash, 0)
    if amt is None or amt < 0 or pts < 0:
        return await reply(ctx, "Usage: `$tmset <id> <cash> <points>`", RED)
    tm()["cfg"].setdefault(pid, {}).update(cash=amt, pts=pts)
    save()
    await reply(ctx, f"`{pid}` עודכן: 💰 {fmt(amt)} | ⭐ {pts}\nחל מהמשימות הבאות (או אחרי `$tmreroll`).", GREEN)

@bot.command(name="tmtoggle")
@owner_chk
async def tmtoggle(ctx, pid: str):
    if pid not in {p[0] for p in POOL}:
        return await reply(ctx, "מזהה משימה לא קיים. `$tmlist`", RED)
    c = tm()["cfg"].setdefault(pid, {})
    c["on"] = not c.get("on", True)
    save()
    await reply(ctx, f"`{pid}` {'🟢 פעילה' if c['on'] else '🔴 כבויה'}", GREEN)

@bot.command(name="tmreroll")
@owner_chk
async def tmreroll(ctx):
    T = tm()
    T.update(prog={}, done={}, missions=pick_missions())
    save()
    await reply(ctx, "הוגרלו משימות חדשות להיום (ההתקדמות אופסה).", GREEN)

_tm_ready = False

async def tm_ready():
    global _tm_ready
    if _tm_ready:
        return
    _tm_ready = True
    await loaded.wait()
    bot.add_view(MainPanel())
    try:
        await bot.tree.sync()
    except Exception as ex:
        print("slash sync failed:", repr(ex))

bot.add_listener(tm_ready, "on_ready")
