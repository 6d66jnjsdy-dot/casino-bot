import discord, os, random, re, sys, time, datetime
from discord import app_commands
from core import *
# ================= TEAM MISSIONS =================
TM_MAX = 10
TM_COLOR = 0x8E9BFF                                   # תכלת-סגול
MONTH_PRIZES = (25_000_000, 15_000_000, 8_000_000)    # לכל חבר ב-3 הראשונות
DAILY_MIN, DAILY_MAX = 3, 7                           # כמה משימות מוגרלות ביום
CHAL_PTS, CHAL_CASH = 250, 5_000_000

# id, kind, game, target, text, cash, points, bonus (kind, value, minutes)
POOL = [
    ("play",  "play",  "",              10,        "שחק {n} משחקים",                 300_000, 10, None),
    ("win",   "win",   "",              5,         "נצח {n} משחקים",                 600_000, 15, ("boost", 10, 15)),
    ("bet",   "bet",   "",              5_000_000, "הימר בסך הכל {n}",               500_000, 15, None),
    ("profit","profit","",              3_000_000, "הרוויח {n} רווח נקי",            1_000_000, 20, ("luck", 1.5, 20)),
    ("mines", "gplay", "mines",         4,         "שחק {n} משחקי Mines",            400_000, 10, None),
    ("bj",    "gwin",  "blackjack",     3,         "נצח {n} משחקי בלאק ג'ק",         700_000, 15, None),
    ("slots", "gplay", "slots",         8,         "סובב את הסלוטס {n} פעמים",       400_000, 10, None),
    ("rl",    "gplay", "roulette",      3,         "שחק {n} סיבובי רולטה",           400_000, 10, None),
    ("poker", "gplay", "poker",         2,         "שחק {n} משחקי פוקר",             500_000, 12, ("boost", 10, 15)),
    ("mt",    "gplay", "money tower",   3,         "שחק {n} פעמים במגדל הכסף",       500_000, 12, None),
    ("gm",    "gplay", "gm",            3,         "שחק {n} משחקי Gold Mines",       500_000, 12, None),
    ("cf",    "gwin",  "chicken fight", 3,         "נצח {n} קרבות תרנגולים",         500_000, 12, None),
    ("work",  "work",  "",              3,         "עבוד {n} פעמים",                 300_000, 8, None),
    ("crime", "crime", "",              2,         "בצע {n} פשעים",                  400_000, 10, None),
    ("rob",   "rob",   "",              1,         "שדוד שחקן בהצלחה",               800_000, 15, ("luck", 1.5, 15)),
]
SHOP = [
    {"e": "🍀", "n": "מזל קבוצתי",   "p": 150, "k": "luck",  "v": 1.5,       "m": 30},
    {"e": "📈", "n": "רווח מוגבר",   "p": 200, "k": "boost", "v": 10,        "m": 30},
    {"e": "💸", "n": "כסף כפול",     "p": 350, "k": "boost", "v": 100,       "m": 15},
    {"e": "🛡️", "n": "ביטוח הפסדים", "p": 150, "k": "cb",    "v": 15,        "m": 30},
    {"e": "💰", "n": "מענק קבוצתי",  "p": 400, "k": "cash",  "v": 3_000_000, "m": 0},
]
CHALS = {"twin": (60, "לנצח יחד {n} משחקים"), "tbet": (300_000_000, "להמר יחד {n}"),
         "tmis": (15, "להשלים יחד {n} משימות")}

# ---------- data ----------
def tm():
    T = DB.setdefault("tm", {})
    for k, v in (("teams", {}), ("ut", {}), ("prog", {}), ("done", {}), ("pers", {}), ("cfg", {}),
                 ("n", 0), ("custom", []), ("cn", 0)):
        T.setdefault(k, v)
    return T

def shop_items():
    return tm().setdefault("shop", [dict(x) for x in SHOP])

def all_pool():
    return POOL + [tuple(c) for c in tm()["custom"]]

def active_pool():
    cfg = tm()["cfg"]
    return [p for p in all_pool() if cfg.get(p[0], {}).get("on", True)]

def mission_dict(p):
    pid, k, g, n, txt, cash, pts, x = p
    c = tm()["cfg"].get(pid, {})
    return {"id": pid, "k": k, "g": g, "n": n, "t": txt.format(n=fmt(n)),
            "cash": c.get("cash", cash), "pts": c.get("pts", pts), "x": c.get("x", x)}

def pick_missions():
    pool = active_pool()
    count = min(len(pool), random.randint(DAILY_MIN, DAILY_MAX))
    return [mission_dict(p) for p in random.sample(pool, count)]

def month_points(t, month):
    return t.get("mp", {}).get(month, 0)

def pay_month(month):
    rank = sorted((t for t in tm()["teams"].values() if month_points(t, month) > 0),
                  key=lambda t: month_points(t, month), reverse=True)
    for t, prize in zip(rank, MONTH_PRIZES):
        for uid in t["members"]:
            user_data(uid)["cash"] += prize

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
    week = datetime.datetime.now(LOCAL_TZ).strftime("%G-W%V")
    c = T.get("chal")
    if not c or c["week"] != week:
        cfg = T.get("chal_cfg")
        if cfg:
            k, n, pts, cash = cfg["k"], cfg["n"], cfg["pts"], cfg["cash"]
        else:
            k = list(CHALS)[int(week[-2:]) % len(CHALS)]
            n, pts, cash = CHALS[k][0], CHAL_PTS, CHAL_CASH
        c = T["chal"] = {"week": week, "k": k, "n": n, "t": CHALS[k][1].format(n=fmt(n)),
                         "pts": pts, "cash": cash, "prog": {}, "done": []}
        save()
    return c

def user_team(uid):
    T = tm()
    tid = T["ut"].get(str(uid))
    return (tid, T["teams"][tid]) if tid in T["teams"] else (None, None)

def add_points(tid, pts):
    t = tm()["teams"][tid]
    t["pts"] = t.get("pts", 0) + pts
    month = day()["month"]
    mp = t.setdefault("mp", {})
    mp[month] = mp.get(month, 0) + pts

def leave_team(uid):
    T = tm()
    tid, t = user_team(uid)
    if not t:
        return None
    t["members"].remove(uid)
    T["ut"].pop(str(uid), None)
    if not t["members"]:
        T["teams"].pop(tid, None)
    elif t["owner"] == uid:
        t["owner"] = t["members"][0]
    save()
    return t["name"]

# ---------- rewards ----------
def active(rec, key):
    v = rec.get(key)
    return v[0] if v and v[1] > time.time() else 0

def perk_val(uid, key):
    best = active(tm()["pers"].get(str(uid), {}), key)
    _, t = user_team(uid)
    return max(best, active(t.get("perks", {}), key)) if t else best

def reward_text(k, v, m):
    if k == "luck":
        return f"🍀 מזל x{v:g} ל-{m} דק׳"
    if k == "boost":
        return f"💸 כסף כפול ל-{m} דק׳" if v == 100 else f"📈 +{v:g}% רווח ל-{m} דק׳"
    if k == "cb":
        return f"🛡️ החזר {v:g}% מהפסד ל-{m} דק׳"
    if k == "role":
        return f"🎭 רול <@&{int(v)}>"
    return f"💰 {fmt(v)}"

def rew_text(m):
    bonus = f" · {reward_text(*m['x'])}" if m.get("x") else ""
    return f"💰 {fmt(m['cash'])} · ⭐ {m['pts']}{bonus}"

async def give_role(uid, rid):
    try:
        g = bot.get_guild(tm().get("guild") or 0)
        mem = g.get_member(uid) or await g.fetch_member(uid)
        await mem.add_roles(g.get_role(int(rid)))
    except Exception as ex:
        print("role reward failed:", repr(ex))

def give_reward(uid, x):
    k, v, m = x
    if k == "role":
        bg(give_role(uid, v))
    elif k == "cash":
        user_data(uid)["cash"] += int(v)
    else:
        tm()["pers"].setdefault(str(uid), {})[k] = [v, time.time() + m * 60]

def apply_shop(t, it):
    k, v, m = it["k"], it["v"], it["m"]
    if k in ("luck", "boost", "cb"):
        t.setdefault("perks", {})[k] = [v, time.time() + m * 60]
    else:
        for u in t["members"]:
            give_reward(u, (k, v, m))

# ---------- auto tracking ----------
def mission_hit(m, ev, g):
    return m["k"] == ev or (m["k"] in ("gplay", "gwin") and m["k"][1:] == ev and m["g"] in g)

async def dm_done(uid, m):
    try:
        u = bot.get_user(uid) or await bot.fetch_user(uid)
        await u.send(embed=emb("✅ השלמת משימה", f"**{m['t']}**\n{rew_text(m)}"))
    except Exception:
        pass

def complete(uid, m):
    tm()["done"].setdefault(str(uid), []).append(m["id"])
    user_data(uid)["cash"] += m["cash"]
    tid, _ = user_team(uid)
    if tid:
        add_points(tid, m["pts"])
    if m.get("x"):
        give_reward(uid, m["x"])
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
        add_points(tid, c.get("pts", CHAL_PTS))
        for m in p:
            user_data(int(m))["cash"] += c.get("cash", CHAL_CASH)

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
            key, amount = ("boost", net) if net > 0 else ("cb", -net)
            extra = int(amount * perk_val(user.id, key) / 100)
            if extra > 0:
                user_data(user.id)["bank" if g.startswith("scratch") else "cash"] += extra
        on_game(user, g, bet, net)
        save()
    except Exception as ex:
        print("tm hook failed:", repr(ex))
    return r

def _title_hook(orig):
    def wrapper(user, title, *a, **k):
        r = orig(user, title, *a, **k)
        try:
            on_title(user, title)
        except Exception as ex:
            print("tm hook failed:", repr(ex))
        return r
    return wrapper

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
    for m in list(sys.modules.values()):
        d = getattr(m, "__dict__", None)
        if d is not None and d.get(name) is orig:
            d[name] = wrapper
    globals()[name] = wrapper

_patch("log_game", _o_log_game, _tm_log_game)
_patch("log_event", _o_log_event, _title_hook(_o_log_event))
_patch("log_money", _o_log_money, _title_hook(_o_log_money))
_patch("luck_attempts", _o_luck, _tm_luck)

# ---------- screens ----------
GREY = discord.ButtonStyle.secondary

def emb(title, desc):
    return discord.Embed(title=title, description=desc, color=TM_COLOR)

async def eph(i, text=None, title=None, view=None):
    kw = {"embed": emb(title, text), "ephemeral": True}
    if view:
        kw["view"] = view
    await i.response.send_message(**kw)

class CreateModal(discord.ui.Modal, title="יצירת קבוצה"):
    name = discord.ui.TextInput(label="שם הקבוצה", max_length=20)

    async def on_submit(self, i):
        T = tm()
        name = self.name.value.strip()
        if user_team(i.user.id)[1]:
            return await eph(i, "אתה כבר בקבוצה.")
        if not name or any(t["name"].lower() == name.lower() for t in T["teams"].values()):
            return await eph(i, "השם תפוס, תבחר אחר.")
        T["n"] += 1
        tid = str(T["n"])
        T["teams"][tid] = {"name": name, "owner": i.user.id, "members": [i.user.id], "pts": 0, "mp": {}, "perks": {}}
        T["ut"][str(i.user.id)] = tid
        save()
        await eph(i, f"**{name}** נפתחה ואתה המנהל.")

class InviteView(discord.ui.View):
    def __init__(self, tid, target):
        super().__init__(timeout=86400)
        self.tid, self.target = tid, target

    @discord.ui.button(label="מאשר", style=GREY)
    async def yes(self, i, b):
        T = tm()
        t = T["teams"].get(self.tid)
        if i.user.id != self.target:
            return
        if not t or user_team(i.user.id)[1] or len(t["members"]) >= TM_MAX:
            return await i.response.edit_message(embed=emb("ההזמנה לא תקפה", "הקבוצה מלאה, נסגרה, או שכבר יש לך קבוצה."), view=None)
        t["members"].append(i.user.id)
        T["ut"][str(i.user.id)] = self.tid
        save()
        await i.response.edit_message(embed=emb("הצטרפת", f"אתה בקבוצה **{t['name']}**."), view=None)

    @discord.ui.button(label="לא", style=GREY)
    async def no(self, i, b):
        if i.user.id == self.target:
            await i.response.edit_message(embed=emb("סירבת", "ההזמנה נדחתה."), view=None)

class InviteSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="את מי להזמין?")

    async def callback(self, i):
        tid, t = user_team(i.user.id)
        u = self.values[0]
        if not t or t["owner"] != i.user.id:
            return await eph(i, "רק המנהל יכול להזמין.")
        if u.bot or user_team(u.id)[1] or len(t["members"]) >= TM_MAX:
            return await eph(i, "אי אפשר להזמין אותו (כבר בקבוצה, בוט, או שאין מקום).")
        try:
            await u.send(embed=emb("הזמנה לקבוצה", f"**{i.user.display_name}** מזמין אותך ל-**{t['name']}**."),
                         view=InviteView(tid, u.id))
        except discord.HTTPException:
            return await eph(i, "הפרטי שלו סגור.")
        await eph(i, f"ההזמנה נשלחה ל-{u.mention}.")

async def h_create(i):
    if user_team(i.user.id)[1]:
        return await eph(i, "אתה כבר בקבוצה.")
    await i.response.send_modal(CreateModal())

async def h_team(i):
    tid, t = user_team(i.user.id)
    if not t:
        return await eph(i, "אין לך קבוצה עדיין.")
    text = (f"מנהל: <@{t['owner']}>\nנקודות: ⭐ {t.get('pts', 0)}\n\n**חברים {len(t['members'])}/{TM_MAX}**\n"
            + "\n".join(f"<@{m}>" for m in t["members"]))
    view = None
    if t["owner"] == i.user.id:
        view = discord.ui.View(timeout=300)
        view.add_item(InviteSelect())
    await eph(i, text, t["name"], view)

class LeaveView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=60)

    @discord.ui.button(label="כן, לעזוב", style=GREY)
    async def yes(self, i, b):
        name = leave_team(i.user.id)
        await i.response.edit_message(embed=emb("עזיבה", f"עזבת את **{name}**." if name else "אין לך קבוצה."), view=None)

async def h_leave(i):
    _, t = user_team(i.user.id)
    if not t:
        return await eph(i, "אין לך קבוצה.")
    await eph(i, f"לעזוב את **{t['name']}**?", view=LeaveView())

async def h_missions(i):
    T = day()
    u = str(i.user.id)
    done, prog = T["done"].get(u, []), T["prog"].get(u, {})
    lines = []
    for m in T["missions"]:
        ok = m["id"] in done
        have = m["n"] if ok else min(prog.get(m["id"], 0), m["n"])
        lines.append(f"{'✅' if ok else '▫️'} **{m['t']}**  `{fmt(have)}/{fmt(m['n'])}`\n{rew_text(m)}")
    await eph(i, "\n\n".join(lines) or "אין משימות היום.", "משימות היום")

async def h_top(i):
    month = day()["month"]
    rank = sorted(tm()["teams"].values(), key=lambda t: month_points(t, month), reverse=True)[:10]
    lines = [f"**{n}. {t['name']}**  ⭐ {month_points(t, month)}\n" + " ".join(f"<@{m}>" for m in t["members"])
             for n, t in enumerate(rank, 1)]
    prizes = " / ".join(fmt(p) for p in MONTH_PRIZES)
    await eph(i, ("\n\n".join(lines) or "אין קבוצות עדיין.") + f"\n\nפרסים בסוף החודש: {prizes}", "מובילים")

class ShopBtn(discord.ui.Button):
    def __init__(self, idx, it):
        super().__init__(label=it["n"][:80], style=GREY)
        self.idx, self.name = idx, it["n"]

    async def callback(self, i):
        items = shop_items()
        tid, t = user_team(i.user.id)
        if not t or t["owner"] != i.user.id:
            return await eph(i, "רק המנהל קונה.")
        if self.idx >= len(items) or items[self.idx]["n"] != self.name:
            return await eph(i, "החנות השתנתה, תפתח אותה שוב.")
        it = items[self.idx]
        if t.get("pts", 0) < it["p"]:
            return await eph(i, f"חסרות נקודות ({t.get('pts', 0)}/{it['p']}).")
        t["pts"] -= it["p"]
        apply_shop(t, it)
        save()
        await eph(i, f"**{it['n']}**\n{reward_text(it['k'], it['v'], it['m'])}", "נקנה")

async def h_shop(i):
    _, t = user_team(i.user.id)
    lines = [f"**{it['n']}**  ⭐ {it['p']}\n{reward_text(it['k'], it['v'], it['m'])}" for it in shop_items()]
    view = None
    if t and t["owner"] == i.user.id and lines:
        view = discord.ui.View(timeout=180)
        for n, it in enumerate(shop_items()[:25]):
            view.add_item(ShopBtn(n, it))
    text = "\n\n".join(lines) or "החנות ריקה."
    if t:
        text += f"\n\nיש לכם ⭐ {t.get('pts', 0)}"
    await eph(i, text, "חנות קבוצתית", view)

async def h_chal(i):
    c = chal()
    tid, _ = user_team(i.user.id)
    text = f"**{c['t']}**\nפרס: ⭐ {c.get('pts', CHAL_PTS)} + 💰 {fmt(c.get('cash', CHAL_CASH))} לכל מי שתרם"
    if tid:
        have = min(sum(c["prog"].get(tid, {}).values()), c["n"])
        text += "\n\n" + ("✅ הושלם" if tid in c["done"] else f"`{fmt(have)}/{fmt(c['n'])}`")
    await eph(i, text, "אתגר שבועי")

# ---------- the public panel ----------
BANNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "banner.png")

class TmBtn(discord.ui.Button):
    def __init__(self, key, label, emoji, handler):
        super().__init__(label=label, emoji=emoji, style=GREY, custom_id=f"tm:{key}")
        self.handler = handler

    async def callback(self, i):
        day()
        tm()["guild"] = i.guild_id
        await self.handler(i)

# הכפתורים שנפתחים אחרי לחיצה על "עוד"
MORE = [("team", "הקבוצה שלי", "👥", h_team), ("top", "מובילים", "🏆", h_top),
        ("shop", "חנות קבוצתית", "🛒", h_shop), ("leave", "עזיבת קבוצה", "🚪", h_leave)]

class MoreView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for p in MORE:
            self.add_item(TmBtn(*p))

async def h_more(i):
    await i.response.send_message(view=MoreView(), ephemeral=True)

PANEL = [("create", "יצירת קבוצה", "➕", h_create), ("missions", "משימות יומיות", "📋", h_missions),
         ("chal", "אתגר שבועי", "🔥", h_chal), ("more", "עוד", "📂", h_more)]

class MainPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for p in PANEL:
            self.add_item(TmBtn(*p))

PANEL_TEXT = """אספו את החבר׳ה, עושים משימות ביחד ומטפסים לראש הטבלה 💪

➕ **יצירת קבוצה** - פותחים קבוצה ומזמינים עד {max} חברים
📋 **משימות יומיות** - משימות חדשות כל יום, כסף ונקודות על כל אחת
🔥 **אתגר שבועי** - מטרה אחת גדולה לכל הקבוצה, שווה מאוד

**ובכפתור 📂 עוד:**
👥 **הקבוצה שלי** - מי איתכם וכמה נקודות יש
🏆 **מובילים** - מי שולט החודש (ל-3 הראשונות יש פרסים)
🛒 **חנות קבוצתית** - המנהל קונה בונוסים עם הנקודות
🚪 **עזיבת קבוצה** - נמאס? יוצאים בלחיצה"""

def panel_kwargs():
    e = emb("משימות קבוצתיות", PANEL_TEXT.format(max=TM_MAX))
    kw = {"embed": e, "view": MainPanel()}
    if os.path.isfile(BANNER):
        e.set_image(url="attachment://banner.png")
        kw["file"] = discord.File(BANNER, filename="banner.png")
    else:
        print("banner not found:", BANNER)
    return kw

# ---------- owner slash commands ----------
Ch = app_commands.Choice
BONUS = [Ch(name="מזל", value="luck"), Ch(name="כסף כפול", value="double"), Ch(name="רווח באחוזים", value="boost"),
         Ch(name="ביטוח הפסדים", value="cb"), Ch(name="רול", value="role"), Ch(name="מזומן", value="cash")]
KINDS = [Ch(name=n, value=v) for n, v in (("שחק", "play"), ("נצח", "win"), ("הימור", "bet"), ("רווח", "profit"),
                                          ("עבודה", "work"), ("פשע", "crime"), ("שוד", "rob"))]
GAMES = [Ch(name=g, value=g) for g in ("mines", "blackjack", "slots", "roulette", "poker", "money tower",
                                       "gm", "chicken fight", "heads or tail", "higher or lower", "heist")]

def make_bonus(kind, value, minutes, role):
    """None = no bonus, False = bad input."""
    if not kind:
        return None
    k = kind.value
    if k == "role":
        return ["role", role.id, 0] if role else False
    if k == "double":
        return ["boost", 100, minutes]
    if value <= (1 if k == "luck" else 0):
        return False
    return [k, int(value), 0] if k == "cash" else [k, value, minutes]

async def not_owner(i):
    if i.user.id in OWNER_IDS:
        tm()["guild"] = i.guild_id
        return False
    await eph(i, "רק לבעלים.")
    return True

@bot.tree.command(name="קביעת-משימות", description="הוספת משימה למאגר היומי")
@app_commands.choices(סוג=KINDS, בונוס=BONUS, משחק=GAMES)
@app_commands.describe(יעד="כמה צריך, למשל 10 או 5m", מזומן="למשל 500k", ערך="מזל: 2 | אחוזים: 25 | מזומן: סכום")
async def s_mission(i: discord.Interaction, סוג: app_commands.Choice[str], יעד: str, מזומן: str,
                    נקודות: app_commands.Range[int, 0, 1000000], משחק: app_commands.Choice[str] = None,
                    בונוס: app_commands.Choice[str] = None, ערך: float = 0.0,
                    דקות: app_commands.Range[int, 1, 1440] = 30, רול: discord.Role = None):
    if await not_owner(i):
        return
    T = day()
    n, cash, x = parse_amount(יעד, 0), parse_amount(מזומן, 0), make_bonus(בונוס, ערך, דקות, רול)
    if not n or n <= 0 or cash is None or cash < 0 or x is False:
        return await eph(i, "אחד הערכים לא תקין.")
    if len(T["custom"]) >= 25:
        return await eph(i, "יש כבר 25 משימות, תמחק אחת.")
    k, g = סוג.value, ""
    if משחק and k in ("play", "win"):
        k, g = "g" + k, משחק.value
    label = {"play": "שחק {n} משחקים", "win": "נצח {n} משחקים", "gplay": f"שחק {{n}} משחקי {g}",
             "gwin": f"נצח {{n}} משחקי {g}", "bet": "הימר בסך הכל {n}", "profit": "הרוויח {n} רווח נקי",
             "work": "עבוד {n} פעמים", "crime": "בצע {n} פשעים", "rob": "שדוד {n} פעמים"}[k]
    T["cn"] += 1
    p = [f"c{T['cn']}", k, g, n, label, cash, נקודות, x]
    T["custom"].append(p)
    m = mission_dict(p)
    T["missions"].append(m)
    save()
    await eph(i, f"**{m['t']}**\n{rew_text(m)}", "המשימה נוספה")

@bot.tree.command(name="מחיקת-משימה", description="מחיקת משימה מהמאגר")
async def s_del_mission(i: discord.Interaction, משימה: str):
    if await not_owner(i):
        return
    T = day()
    ids = [p[0] for p in active_pool()] if משימה == "all" else [משימה]
    for pid in ids:
        T["cfg"].setdefault(pid, {})["on"] = False
    T["custom"] = [c for c in T["custom"] if c[0] not in ids]
    T["missions"] = [m for m in T["missions"] if m["id"] not in ids]
    save()
    await eph(i, "נמחק.")

@s_del_mission.autocomplete("משימה")
async def ac_mission(i, current):
    out = [Ch(name="כל המשימות", value="all")]
    out += [Ch(name=p[4].format(n=fmt(p[3]))[:100], value=p[0]) for p in active_pool()]
    return [c for c in out if current in c.name][:25]

@bot.tree.command(name="קביעת-חנות", description="הוספה או עדכון של פריט בחנות")
@app_commands.choices(בונוס=BONUS)
@app_commands.describe(מחיר="בנקודות קבוצה", ערך="מזל: 2 | אחוזים: 25 | מזומן: סכום")
async def s_shop(i: discord.Interaction, שם: app_commands.Range[str, 1, 40], מחיר: app_commands.Range[int, 1, 1000000],
                 בונוס: app_commands.Choice[str], ערך: float = 0.0,
                 דקות: app_commands.Range[int, 1, 1440] = 30, רול: discord.Role = None):
    if await not_owner(i):
        return
    x = make_bonus(בונוס, ערך, דקות, רול)
    if not x:
        return await eph(i, "הערך של הבונוס לא תקין.")
    items = shop_items()
    it = {"e": "", "n": שם, "p": מחיר, "k": x[0], "v": x[1], "m": x[2]}
    old = next((n for n, o in enumerate(items) if o["n"] == שם), None)
    if old is not None:
        items[old] = it
    elif len(items) < 25:
        items.append(it)
    else:
        return await eph(i, "החנות מלאה (25).")
    save()
    await eph(i, f"**{שם}**  ⭐ {מחיר}\n{reward_text(*x)}", "נשמר")

@bot.tree.command(name="מחיקה-מחנות", description="מחיקת פריט מהחנות")
async def s_del_shop(i: discord.Interaction, פריט: str):
    if await not_owner(i):
        return
    items = shop_items()
    items[:] = [o for o in items if o["n"] != פריט]
    save()
    await eph(i, "נמחק.")

@s_del_shop.autocomplete("פריט")
async def ac_shop(i, current):
    return [Ch(name=o["n"], value=o["n"]) for o in shop_items() if current in o["n"]][:25]

@bot.tree.command(name="קביעת-אתגר", description="קביעת האתגר השבועי")
@app_commands.choices(סוג=[Ch(name="ניצחונות", value="twin"), Ch(name="סכום הימורים", value="tbet"),
                           Ch(name="משימות שהושלמו", value="tmis")])
async def s_chal(i: discord.Interaction, סוג: app_commands.Choice[str], יעד: str,
                 נקודות: app_commands.Range[int, 0, 1000000], מזומן: str):
    if await not_owner(i):
        return
    n, cash = parse_amount(יעד, 0), parse_amount(מזומן, 0)
    if not n or n <= 0 or cash is None or cash < 0:
        return await eph(i, "אחד הערכים לא תקין.")
    T = day()
    T["chal_cfg"] = {"k": סוג.value, "n": n, "pts": נקודות, "cash": cash}
    T.pop("chal", None)          # starts right now
    save()
    await eph(i, chal()["t"], "האתגר עודכן")

@bot.tree.command(name="משימות-קבוצתיות", description="שליחת ההודעה לחדר")
async def s_panel(i: discord.Interaction):
    if await not_owner(i):
        return
    day()
    await i.response.send_message(**panel_kwargs())

# ---------- owner text commands: $panel  $sync  $removeteam @member [team] ----------
@bot.listen("on_message")
async def tm_owner_msg(message):
    if message.author.bot or message.author.id not in OWNER_IDS or not message.guild:
        return
    parts = message.content.strip().split(maxsplit=2)
    cmd = parts[0].lower() if parts else ""
    if cmd == "$removeteam":
        m = re.fullmatch(r"<@!?(\d{15,20})>|(\d{15,20})", parts[1]) if len(parts) > 1 else None
        if not m:
            return                                   # no target: stay silent
        uid = int(m.group(1) or m.group(2))
        _, t = user_team(uid)
        if not t or (len(parts) > 2 and parts[2].strip().lower() != t["name"].lower()):
            return await message.channel.send(embed=emb(None, "הוא לא בקבוצה הזאת."))
        name = leave_team(uid)
        await message.channel.send(embed=emb(None, f"<@{uid}> הוצא מ-**{name}**."))
    elif cmd == "$sync":
        try:
            bot.tree.copy_global_to(guild=message.guild)
            cmds = await bot.tree.sync(guild=message.guild)
            await message.channel.send(f"סונכרנו {len(cmds)} פקודות.")
        except Exception as ex:
            await message.channel.send(f"הסנכרון נכשל: `{ex!r}`"[:1900])
    elif cmd in ("$panel", "$פאנל"):
        day()
        tm()["guild"] = message.guild.id
        await message.channel.send(**panel_kwargs())
        try:
            await message.delete()
        except discord.HTTPException:
            pass

_tm_ready = False

async def tm_ready():
    global _tm_ready
    if _tm_ready:
        return
    _tm_ready = True
    await loaded.wait()
    bot.add_view(MainPanel())
    bot.add_view(MoreView())
    for g in list(bot.guilds):
        try:
            bot.tree.copy_global_to(guild=g)
            await bot.tree.sync(guild=g)
        except Exception as ex:
            print("slash sync failed:", g.id, repr(ex))

bot.add_listener(tm_ready, "on_ready")
