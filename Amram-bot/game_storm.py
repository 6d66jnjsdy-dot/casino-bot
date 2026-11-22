import discord, random, json, os, asyncio, io, signal, math, time, base64, re, datetime, sys
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageFilter, features
from discord.ext import commands, tasks
from aiohttp import web
from core import *
# ================= STORM (frozen event games) =================
# Owner:    $stormset on [duration]   /   $stormset off
#           - with a duration: every player can use the Storm once every STORM_COOLDOWN
#           - WITHOUT a duration: the Storm never ends and nobody has any limit
#           $bonusstorm <roulette|mines|mt|gm|all> <@role | money | luck | mult | off>
#           - decides what a frozen tile / rescue gives in each game. Amounts are random (see CONFIG).
# Player:   $storm -> press a game button. The player's NEXT normal command of that game ($mines / $mt / $gm /
#           $roulette) becomes the Storm game. After it, the Storm is locked for 3 hours.
# The owner never has a limit. Everything you may want to tune is in the CONFIG block below.

# ---------- CONFIG ----------
EMOJI.setdefault("ice", "🧊")

STORM_COOLDOWN = 3 * 3600                          # one Storm game every 3 hours per player
STORM_LIMITED = {"roulette", "mines", "mt", "gm"}  # games that count for the limit (remove one to make it free)

# Bonuses ($bonusstorm). Every value is picked at random inside its range, every time.
STORM_LUCK_RANGE, STORM_LUCK_SECONDS = (1.1, 2.0), 15 * 60     # luck x1.1 - x2 for 15 minutes, in every game
STORM_MULT_RANGE, STORM_MULT_SECONDS = (1.1, 2.0), 7 * 60      # win multiplier x1.1 - x2 for 7 minutes, in that game
STORM_MONEY_RANGE = (0.5, 1.5)                                 # money bonus = bet x (this range)
# role = the role the owner chose, given permanently
STORM_BONUS_DEFAULT = {"roulette": "money", "mines": "mult", "mt": "money", "gm": "off"}   # until the owner sets it
GAME_LABEL = {"roulette": "Roulette", "mines": "Mines", "mt": "Money Tower", "gm": "Gold Mines"}

# Mines Frozen: 3x4 (like $mines), 1 bomb, 2 frozen tiles (always diamonds, each gives a bonus).
# One multiplier per diamond (11). The first 2 are the frozen ones, so they are tiny.
STORM_MINES_MULT = [1.01, 1.02, 1.05, 1.15, 1.31, 1.53, 1.84, 2.3, 3.07, 4.6, 9.2]

# Gold Mines: 2 bombs become snow tiles (random prize multiplier), 1 more bomb becomes a guaranteed item.
GM_ICE_MULT = [(1.5, 50), (2.0, 35), (3.0, 15)]
GM_GUARANTEED = [("stone", 45), ("diamond", 30), ("coin", 15), ("bag", 10)]   # coin and bag are rarer

# ---------- Storm state ----------
def storm_active():
    s = DB.get("storm")
    if not s:
        return False
    until = s.get("until")
    if until and time.time() >= until:
        DB.pop("storm", None)
        save()
        return False
    return True

def storm_limited(uid, game=None):
    """True when this player is under the Storm limit (the owner and a Storm without an end time are never limited)."""
    if uid in OWNER_IDS:
        return False
    s = DB.get("storm") or {}
    if not s.get("until"):
        return False
    return game is None or game in STORM_LIMITED

def storm_limit_left(uid, game=None):
    if not storm_limited(uid, game):
        return 0
    last = DB.get("storm_last", {}).get(str(uid), 0)
    return max(0, int(last + STORM_COOLDOWN - time.time()))

def storm_mark(uid, game):
    """Called when a Storm game really starts: the 3 hour wait begins and the armed Storm is used up."""
    DB.get("storm_armed", {}).pop(str(uid), None)
    if storm_limited(uid, game):
        DB.setdefault("storm_last", {})[str(uid)] = int(time.time())
    save()

def storm_wait_text(seconds):
    h, r = divmod(int(seconds), 3600)
    m, s = divmod(r, 60)
    return " ".join(f"{v}{u}" for v, u in ((h, "h"), (m, "m"), (s, "s")) if v) or "0s"

def storm_arm(uid, game):
    DB.setdefault("storm_armed", {})[str(uid)] = {"game": game}
    save()

def storm_armed(uid, game):
    a = DB.get("storm_armed", {}).get(str(uid))
    if a and a.get("game") == game and storm_active() and not storm_limit_left(uid, game):
        return a
    return None

# ---------- Bonuses ----------
async def storm_give_role(user, role):
    try:
        await user.add_roles(role, reason="Storm bonus")
    except Exception as ex:
        print("Storm role failed:", repr(ex))

def storm_timed_mult(uid, game):
    d = DB.get("storm_mult_t", {}).get(str(uid), {}).get(game)
    if not d:
        return 1
    if time.time() >= d["until"]:
        DB["storm_mult_t"][str(uid)].pop(game, None)
        save()
        return 1
    return d["value"]

def storm_bonus(user, game, bet, scale=1.0):
    """Gives the bonus the owner chose for this game. Returns (text, cash_given), or None when it is off."""
    cfg = DB.get("storm_bonus", {}).get(game) or {"type": STORM_BONUS_DEFAULT[game]}
    kind, uid, now = cfg.get("type"), str(user.id), time.time()
    if kind == "money":
        amt = max(1, int(bet * random.uniform(*STORM_MONEY_RANGE) * scale))
        user_data(user.id)["cash"] += amt
        save()
        return f"Money: {fmt(amt)} {cur()}", amt
    if kind == "luck":
        v = round(random.uniform(*STORM_LUCK_RANGE), 2)
        old = DB.setdefault("storm_luck", {}).get(uid)
        if old and old["until"] > now:
            v = max(v, old["value"])
        DB["storm_luck"][uid] = {"value": v, "until": int(now + STORM_LUCK_SECONDS)}
        save()
        return f"Luck x{v} for {STORM_LUCK_SECONDS // 60} minutes", 0
    if kind == "mult":
        v = round(random.uniform(*STORM_MULT_RANGE), 2)
        mine = DB.setdefault("storm_mult_t", {}).setdefault(uid, {})
        old = mine.get(game)
        if old and old["until"] > now:
            v = max(v, old["value"])
        mine[game] = {"value": v, "until": int(now + STORM_MULT_SECONDS)}
        save()
        return f"x{v} on {GAME_LABEL[game]} for {STORM_MULT_SECONDS // 60} minutes", 0
    if kind == "role":
        guild = getattr(user, "guild", None)
        role = guild.get_role(cfg.get("role")) if guild else None
        if role is None:
            return "Role (not found, tell the staff)", 0
        bg(storm_give_role(user, role))
        return f"Role: {role.name}", 0
    return None

def bonus_line(res):
    return [f"{EMOJI['ice']} {res[0]}"] if res else []

# ---------- Luck: a player's Storm luck works in every game (the global $luck still works as before) ----------
_orig_luck = luck_attempts

def _personal_luck(uid):
    d = DB.get("storm_luck", {}).get(str(uid))
    if not d:
        return 1
    if time.time() >= d["until"]:
        DB["storm_luck"].pop(str(uid), None)
        save()
        return 1
    v = d["value"]
    n = int(v)
    return n + (1 if random.random() < v - n else 0)

def storm_luck_attempts(uid):
    return max(_orig_luck(uid), _personal_luck(uid))

for _m in list(sys.modules.values()):
    try:
        if getattr(_m, "luck_attempts", None) is _orig_luck:
            _m.luck_attempts = storm_luck_attempts
    except Exception:
        pass

# ---------- Timed multipliers: every board game pays them out at cashout ----------
_bv_payout, _mines_payout = BoardView.payout, Mines.payout

def _storm_bv_payout(self):
    m = storm_timed_mult(self.user.id, self.multi_key)
    if m > 1 and self.profit > 0:
        self.profit = self.profit * m
    _bv_payout(self)

def _storm_mines_payout(self):
    m = storm_timed_mult(self.user.id, "mines")
    if m > 1 and self.profit > 0:
        self.profit = self.profit * m
    _mines_payout(self)

BoardView.payout, Mines.payout = _storm_bv_payout, _storm_mines_payout

# ---------- shared embed ----------
def storm_result(view, lost, lines):
    found = sum(1 for i in view.revealed if view.board[i] != "bomb")
    extra = f"You found {found} {EMOJI['diamond']}\n" + "".join(f"{l}\n" for l in lines)
    return result_embed(view.user, not lost, view.bet if lost else int(view.profit), extra)

# ================= FREEZE PICKER (Money Tower) =================
# The chosen tiles are only marked (green) while the player is choosing. Inside the game NOTHING shows where they are.
class FreezePick(OwnedView):
    touch = True

    def __init__(self, user, bet, token, ttl, hint, cols, rows, same_row, launch):
        super().__init__(timeout=60)
        self.user, self.bet, self.token = user, bet, token
        self.ttl, self.hint, self.cols, self.same_row, self.launch = ttl, hint, cols, same_row, launch
        self.picks, self.launched, self.message, self.btns = [], False, None, []
        for i in range(cols * rows):
            b = discord.ui.Button(style=discord.ButtonStyle.secondary, label=EMPTY, row=i // cols)
            b.callback = self.pick(i)
            self.btns.append(b)
            self.add_item(b)

    def text(self):
        return f"**{self.user.name}'s Game**\n{self.ttl}. {self.hint}"

    def mark(self, i, on):
        self.btns[i].style = discord.ButtonStyle.success if on else discord.ButtonStyle.secondary

    def pick(self, i):
        async def cb(interaction):
            if self.launched or i in self.picks:
                if not interaction.response.is_done():
                    await interaction.response.defer()
                return
            if self.same_row and self.picks and self.picks[0] // self.cols != i // self.cols:
                for p in self.picks:        # a tile from another row: start the choice again from this tile
                    self.mark(p, False)
                self.picks = []
            self.picks.append(i)
            self.mark(i, True)
            if len(self.picks) < 2:
                return await interaction.response.edit_message(view=self)
            self.launched = True
            self.stop()
            try:
                await self.launch(self, interaction, list(self.picks))
            except Exception:
                cancel_game(self.user, self.token, self.bet)
                raise
        return cb

    async def on_timeout(self):
        if self.launched:
            return
        pending_done(self.token)
        user_data(self.user.id)["cash"] += self.bet
        save()
        log_money(self.user, "STORM | TIMEOUT", f"Bet of {fmt(self.bet)} {cur()} was returned", YELLOW)
        if self.message:
            await self.message.edit(content="Timed out, your bet was returned.", view=None)

async def start_picker(ctx, amount, usage, game, ttl, hint, cols, rows, same_row, launch):
    bet = await take_bet(ctx, amount, usage, track=True)
    if not bet:
        return
    storm_mark(ctx.author.id, game)
    view = FreezePick(ctx.author, bet, str(ctx.message.id), ttl, hint, cols, rows, same_row, launch)
    try:
        view.message = await ctx.reply(content=view.text(), view=view, mention_author=False)
    except Exception:
        cancel_game(ctx.author, view.token, bet)
        raise

async def start_storm_board(ctx, cls, amount, usage, game):
    bet = await take_bet(ctx, amount, usage, track=True)
    if not bet:
        return
    storm_mark(ctx.author.id, game)
    view = cls(ctx.author, bet, str(ctx.message.id))
    try:
        view.message = await ctx.reply(content=view.header, view=view, mention_author=False)
    except Exception:
        cancel_game(ctx.author, view.token, bet)
        raise

# ================= 💣 MINES FROZEN =================
# Looks exactly like $mines (same box, same colours, same result card).
# The player first picks 2 tiles in a box of the same look, then the normal Mines box opens.
class StormMines(Mines):
    game_name = "Storm Mines"

    def __init__(self, user, bet, token, frozen):
        self.frozen, self.bonus_lines = set(frozen), []
        old = BUILDERS["mines"]
        BUILDERS["mines"] = self.storm_board          # Mines.__init__ takes its board from here
        try:
            super().__init__(user, bet, token)
        finally:
            BUILDERS["mines"] = old

    def storm_board(self):
        board = ["diamond"] * 12                      # 3x4 like $mines: 1 bomb, 2 frozen diamonds, 9 diamonds
        board[random.choice([i for i in range(12) if i not in self.frozen])] = "bomb"   # never under a freeze
        for i in self.frozen:
            board[i] = "ice"
        return board

    def earn(self):
        n = min(len(self.revealed), len(STORM_MINES_MULT))
        self.profit = self.bet * (STORM_MINES_MULT[n - 1] - 1) if n else 0

    def reveal(self, i):
        super().reveal(i)
        if self.board[i] == "ice":
            self.bonus_lines += bonus_line(storm_bonus(self.user, "mines", self.bet))

    def luck_fix(self, idx):
        if self.board[idx] != "bomb":
            return False
        pool = [i for i in range(len(self.board)) if i not in self.revealed and i != idx and i not in self.frozen]
        for _ in range(luck_attempts(self.user.id) - 1):
            if not pool:
                return False
            j = random.choice(pool)
            if self.board[j] != "bomb":
                self.board[idx], self.board[j] = self.board[j], "bomb"
                return True
        return False

    def show_result(self, lost):
        amt = self.bet if lost else int(self.profit)
        line = f"- You Lost {fmt(amt)}!" if lost else f"+ You Won {fmt(amt)}!"
        found = sum(1 for i in self.revealed if self.board[i] != "bomb")
        cash = user_data(self.user.id)["cash"]
        bonus = "".join(f"{l}\n" for l in self.bonus_lines)
        text = (f"**{self.user.name}**\n## Result\nYou found {found} {EMOJI['diamond']}\n{bonus}"
                f"```diff\n{line}\n```\nYou now have {fmt(cash)} {cur()}.")
        head = discord.ui.Section(discord.ui.TextDisplay(text),
                                  accessory=discord.ui.Thumbnail(self.user.display_avatar.url))
        self.clear_items()
        self.add_item(discord.ui.Container(head, accent_colour=RED if lost else GREEN))

class MinesPick(discord.ui.LayoutView):
    def __init__(self, user, bet, token):
        super().__init__(timeout=60)
        self.user, self.bet, self.token = user, bet, token
        self.picks, self.launched, self.message = [], False, None
        self.btns = [self._tile(i) for i in range(12)]
        rows = [discord.ui.ActionRow(*self.btns[i:i + 3]) for i in range(0, 12, 3)]
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(f"**{user.name}'s Game**\nChoose 2 tiles to freeze. They are safe diamonds that give a bonus."),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            *rows,
            accent_colour=MINES_COLOR))

    def _tile(self, idx):
        b = discord.ui.Button(style=discord.ButtonStyle.secondary, label=EMPTY)

        async def cb(interaction):
            await self.choose(interaction, idx)
        b.callback = cb
        return b

    async def interaction_check(self, interaction):
        if interaction.user.id == self.user.id or may_play(interaction, self.user.id):
            return True
        await interaction.response.send_message("This is not your game!", ephemeral=True)
        return False

    async def choose(self, interaction, idx):
        if self.launched or idx in self.picks:
            if not interaction.response.is_done():
                await interaction.response.defer()
            return
        self.picks.append(idx)
        self.btns[idx].style = discord.ButtonStyle.success
        if len(self.picks) < 2:
            return await interaction.response.edit_message(view=self)
        self.launched = True
        self.stop()
        try:
            game = StormMines(self.user, self.bet, self.token, self.picks)
            game.message = interaction.message
            await interaction.response.edit_message(view=game)
        except Exception:
            cancel_game(self.user, self.token, self.bet)
            raise

    async def on_timeout(self):
        if self.launched:
            return
        pending_done(self.token)
        user_data(self.user.id)["cash"] += self.bet
        save()
        log_money(self.user, "STORM | TIMEOUT", f"Bet of {fmt(self.bet)} {cur()} was returned", YELLOW)
        if self.message:
            self.clear_items()
            self.add_item(discord.ui.Container(discord.ui.TextDisplay("Timed out, your bet was returned."), accent_colour=RED))
            await self.message.edit(view=self)

async def start_mines_pick(ctx, amount, usage):
    bet = await take_bet(ctx, amount, usage, track=True)
    if not bet:
        return
    storm_mark(ctx.author.id, "mines")
    view = MinesPick(ctx.author, bet, str(ctx.message.id))
    try:
        view.message = await ctx.reply(view=view, mention_author=False)
    except Exception:
        cancel_game(ctx.author, view.token, bet)
        raise

# ================= 🥶 MONEY TOWER FROZEN =================
class StormTower(MoneyTower):
    game_name = "Storm Money Tower"

    def __init__(self, user, bet, token, frozen):
        self.frozen, self.rows_done, self.bonus_lines = set(frozen), 0, []
        super().__init__(user, bet, token)

    def recalc(self):
        self.profit = self.bet * (MT_MULT[self.climbed - 1] - 1) if self.climbed else 0
        self.profit_btn.label = f"Profit: {fmt(self.profit)}"

    def reveal(self, i):
        kind, t = self.board[i], self.tiles[i]
        self.revealed.add(i)
        t.disabled = True
        if kind == "bomb":
            t.emoji, t.style = EMOJI["bomb"], discord.ButtonStyle.danger
        else:
            t.emoji, t.style = MT_SAFE, discord.ButtonStyle.success
            self.climbed += 1
            self.rows_done += 1
            self.recalc()

    def thaw(self, i):
        """A frozen bomb: nothing is lost, the row gives no multiplier, only a small bonus."""
        t = self.tiles[i]
        self.revealed.add(i)
        t.disabled, t.emoji, t.style = True, EMOJI["ice"], discord.ButtonStyle.success
        self.rows_done += 1
        self.bonus_lines += bonus_line(storm_bonus(self.user, "mt", self.bet, scale=0.5))

    async def click(self, interaction, idx):
        if not interaction.response.is_done():
            await interaction.response.defer()
        if self.done or idx in self.revealed or idx // 3 != 4 - self.rows_done:
            return
        if idx not in self.frozen and self.luck_fix(idx):
            spy(self)
        kind = self.board[idx]
        if kind == "bomb" and idx in self.frozen:
            self.thaw(idx)
            return await self.push(interaction)
        self.reveal(idx)
        if kind == "bomb":
            return await self.finish(interaction, True)
        await self.push(interaction)

    def embed(self, lost):
        lines = "".join(f"{l}\n" for l in self.bonus_lines)
        return result_embed(self.user, not lost, self.bet if lost else int(self.profit),
                            f"You climbed {self.rows_done} rows.\n{lines}")

async def _launch_tower(pick, interaction, picks):
    game = StormTower(pick.user, pick.bet, pick.token, picks)
    game.message = interaction.message
    await interaction.response.edit_message(content=game.header, embed=None, view=game)

# ================= ⛏️ GOLD MINES (SNOW) =================
class StormGM(GoldMines):
    game_name = "Storm Gold Mines"

    def __init__(self, user, bet, token=None):
        self.ice_hits, self.bonus_lines = [], []
        super().__init__(user, bet, token)

    def make_board(self):
        board = take(self.user.id, "gm")
        a, b, c = random.sample([i for i, k in enumerate(board) if k == "bomb"], 3)
        board[a] = board[b] = "ice"            # 2 random bombs become snow tiles (hidden like every other tile)
        board[c] = random.choices([k for k, _ in GM_GUARANTEED], weights=[w for _, w in GM_GUARANTEED])[0]   # +1 guaranteed item
        return board

    def earn(self, kind):
        if kind == "ice":
            m = random.choices([m for m, _ in GM_ICE_MULT], weights=[w for _, w in GM_ICE_MULT])[0]
            self.ice_hits.append(m)
            self.profit += self.bet * (m - 1)
            self.bonus_lines += bonus_line(storm_bonus(self.user, "gm", self.bet))
        else:
            super().earn(kind)

    def embed(self, lost):
        return storm_result(self, lost, [f"{EMOJI['ice']} Snow tile: x{m}" for m in self.ice_hits] + self.bonus_lines)

# ================= 🎰 ROULETTE - FROZEN RESCUE (the normal 30 second round) =================
# A Storm bet is a normal roulette bet (same round, same 30 seconds) that carries 2 RANDOM "frozen" numbers.
# If the bet loses and the ball lands on a frozen number: the bet is returned + the bonus the owner chose.
# This runner replaces run_roulette (patched below), it behaves exactly like the original for normal bets.
async def storm_run_roulette(cid, rnd):
    try:
        await asyncio.sleep(max(0, rnd["end"] - time.time()))
        if ROUNDS.get(cid) is rnd:
            ROUNDS.pop(cid, None)
        bets = rnd["bets"]
        winner = random.randint(0, 36)
        for _ in range(luck_attempts(0) - 1):
            if any(b["pick"][1](winner) for b in bets):
                break
            winner = random.randint(0, 36)
        for uid in {b["user"].id for b in bets}:                 # a player's Storm luck: extra tries for his own bets
            tries = _personal_luck(uid)
            mine = [b for b in bets if b["user"].id == uid]
            for _ in range(tries - 1):
                if any(b["pick"][1](winner) for b in mine):
                    break
                winner = random.randint(0, 36)
        color_name = roul_color(winner)
        lines = []
        for b in bets:
            hit = b["pick"][1](winner)
            fr = b.get("frozen")
            rescued = (not hit) and bool(fr) and winner in fr
            bonus_cash, bonus_text = 0, ""
            if hit:
                win = b["per"] * b["pick"][2]
            elif rescued:
                win = b["per"]                                   # the bet is returned
                res = storm_bonus(b["user"], "roulette", b["per"])
                if res:
                    bonus_text, bonus_cash = res
            else:
                win = 0
            net = win - b["per"]
            if hit and net > 0:
                win += multi_extra("roulette", net)
                net = win - b["per"]
                m = storm_timed_mult(b["user"].id, "roulette")
                if m > 1:
                    win += int(net * (m - 1))
                    net = win - b["per"]
            DB.get("pending", {}).pop(b["token"], None)
            user_data(b["user"].id)["cash"] += win
            log_game(b["user"], "Storm Roulette" if fr else "roulette", b["per"], net + bonus_cash)
            if hit:
                lines.append(f"🏆 {b['user'].mention} Won - {fmt(win)} {cur()}")
            elif rescued:
                lines.append(f"🧊 {b['user'].mention} Frozen Rescue - bet returned" + (f", {bonus_text}" if bonus_text else ""))
            else:
                lines.append(f"❌ {b['user'].mention} Lost")
        save()
        frozen_all = sorted({n for b in bets for n in (b.get("frozen") or [])})
        frozen_line = f"\nFrozen numbers: {', '.join(map(str, frozen_all))}" if frozen_all else ""
        e = discord.Embed(color=ROUL_COLOR, title="Roulette Results", description=(
            f"The ball landed on **{winner} ({color_name.capitalize()})**{frozen_line}\n\n**Results**\n" + "\n".join(lines)))
        await rnd["channel"].send(embed=e, allowed_mentions=discord.AllowedMentions.none())
    except Exception as ex:
        print("Roulette failed:", repr(ex))
        if ROUNDS.get(cid) is rnd:
            ROUNDS.pop(cid, None)
        for b in rnd["bets"]:
            if DB.get("pending", {}).pop(b["token"], None) is not None:
                user_data(b["user"].id)["cash"] += b["per"]
        save()

try:
    sys.modules["game_roulette"].run_roulette = storm_run_roulette
except Exception as _ex:
    print("Storm: could not patch run_roulette:", repr(_ex))

# ================= HOOKS: the normal commands become the Storm game when the player armed it =================
def install_storm_hooks():
    mines_cmd, gm_cmd, mt_cmd, roul_cmd = (bot.get_command(n) for n in ("mines", "gm", "mt", "roulette"))
    o_mines, o_gm, o_mt, o_roul = mines_cmd.callback, gm_cmd.callback, mt_cmd.callback, roul_cmd.callback

    async def mines_hook(ctx, amount: str = None):
        if ctx.prefix.lower() != "s$" and storm_armed(ctx.author.id, "mines"):
            return await start_mines_pick(ctx, amount, "mines <amount | half | all>")
        return await o_mines(ctx, amount)

    async def gm_hook(ctx, amount: str = None):
        if storm_armed(ctx.author.id, "gm"):
            return await start_storm_board(ctx, StormGM, amount, "gm <amount | half | all>", "gm")
        return await o_gm(ctx, amount)

    async def mt_hook(ctx, amount: str = None):
        if storm_armed(ctx.author.id, "mt"):
            return await start_picker(
                ctx, amount, "mt <amount | half | all>", "mt", "Choose 2 tiles in one row to freeze",
                "The bottom row is the first row. If the bomb is under a frozen tile, you keep climbing "
                "without a multiplier and get a bonus.", 3, 5, True, _launch_tower)
        return await o_mt(ctx, amount)

    async def roul_hook(ctx, amount: str = None, *, picks: str = None):
        if not storm_armed(ctx.author.id, "roulette"):
            return await o_roul(ctx, amount, picks=picks)
        choices = roul_pick_list(picks) or []
        taken = {int(c[0]) for c in choices if c[0].isdigit()}      # never freeze a number the player bet on
        nums = random.sample([n for n in range(37) if n not in taken], 2)
        await o_roul(ctx, amount, picks=picks)
        base = str(ctx.message.id)
        rnd = ROUNDS.get(ctx.channel.id)
        mine = [b for b in (rnd["bets"] if rnd else []) if b["token"].split(":")[0] == base]
        if mine:                                   # the bet was really placed: it carries the frozen numbers
            for b in mine:
                b["frozen"] = list(nums)
            storm_mark(ctx.author.id, "roulette")

    mines_cmd.callback, gm_cmd.callback, mt_cmd.callback, roul_cmd.callback = mines_hook, gm_hook, mt_hook, roul_hook

try:
    install_storm_hooks()
except Exception as _ex:
    print("Storm: could not install command hooks:", repr(_ex))

# ================= PANEL ($storm) =================
STORM_GAMES = (("roulette", "🎰", "Roulette", "$roulette <amount> <bet>", "two frozen numbers can save your bet"),
               ("mines", "💣", "Mines", "$mines <amount>", "freeze 2 tiles, each hides a bonus"),
               ("mt", "🥶", "Money Tower", "$mt <amount>", "freeze 2 tiles in one row"),
               ("gm", "⛏️", "Gold Mines", "$gm <amount>", "snow tiles instead of bombs"))
STORM_ACCENT = 0x8FD3F4

class StormPanel(discord.ui.LayoutView):
    def __init__(self, user):
        super().__init__(timeout=120)
        self.user, self.message = user, None
        buttons = []
        for key, emoji, label, _, _ in STORM_GAMES:
            b = discord.ui.Button(style=discord.ButtonStyle.success, label=label, emoji=emoji)
            b.callback = self.opener(key)
            buttons.append(b)
        games = "\n".join(f"{e} **{l}**  -  {d}" for _, e, l, _, d in STORM_GAMES)
        status = ("✅ Your Storm is ready. After you play it, the next one opens in 3 hours."
                  if storm_limited(user.id) else "✨ No limits for you right now.")
        head = discord.ui.Section(
            discord.ui.TextDisplay("## ❄️ The Storm\nPick a game. Your next one turns into a frozen Storm game with a surprise inside."),
            accessory=discord.ui.Thumbnail(user.display_avatar.url))
        self.add_item(discord.ui.Container(
            head,
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.TextDisplay(games),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.ActionRow(*buttons),
            discord.ui.TextDisplay(status),
            accent_colour=STORM_ACCENT))

    async def interaction_check(self, interaction):
        if interaction.user.id == self.user.id:
            return True
        await interaction.response.send_message("This is not your panel!", ephemeral=True)
        return False

    def opener(self, game):
        async def cb(interaction):
            if not storm_active():
                return await interaction.response.send_message("The Storm is not active right now.", ephemeral=True)
            left = storm_limit_left(self.user.id, game)
            if left:
                return await interaction.response.send_message(
                    f"You can use the Storm again in {storm_wait_text(left)}.", ephemeral=True)
            storm_arm(self.user.id, game)
            self.stop()
            _, emoji, name, cmd, _ = next(g for g in STORM_GAMES if g[0] == game)
            self.clear_items()
            self.add_item(discord.ui.Container(
                discord.ui.TextDisplay(f"## {emoji} {name} is ready\nYour next `{cmd}` is the Storm game. Good luck! ❄️"),
                accent_colour=GREEN))
            await interaction.response.edit_message(view=self)
        return cb

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.delete()
            except discord.HTTPException:
                pass

# ================= COMMANDS =================
@bot.command(name="storm", usage="storm")
async def storm(ctx):
    if not storm_active():
        return await reply(ctx, "The Storm is not active right now.", BLUE)
    left = storm_limit_left(ctx.author.id)
    if left:
        return await reply(ctx, f"You can use the Storm again in **{storm_wait_text(left)}**.", RED)
    view = StormPanel(ctx.author)
    view.message = await ctx.reply(view=view, mention_author=False)

@bot.command(name="stormset", usage="stormset <on [duration] | off>")
async def stormset(ctx, mode: str = None, *, duration: str = None):
    if ctx.author.id not in OWNER_IDS:
        return
    mode = (mode or "").lower()
    if mode == "on":
        secs = parse_duration(duration) if duration else None
        if duration and secs is None:
            return await reply(ctx, "Usage: `$stormset on [duration]` (for example `2h`, `1d`, `30m`)", RED)
        DB["storm"] = {"until": int(time.time() + secs) if secs else 0}
        save()
        note = f"{fmt_left(DB['storm']['until'])}, one game every 3 hours per player" if secs else "no end time, no limits for anyone"
        return await reply(ctx, f"**Storm is ON** ({note}).", BLUE)
    if mode == "off":
        DB.pop("storm", None)
        save()
        return await reply(ctx, "Storm is OFF.", BLUE)
    state = f"ON ({fmt_left(DB['storm']['until'])})" if storm_active() else "OFF"
    await reply(ctx, f"Storm is **{state}**. Usage: `$stormset on [duration]` / `$stormset off`", BLUE)

BONUS_GAMES = {"roulette": "roulette", "רולטה": "roulette", "mines": "mines", "מיינס": "mines",
               "mt": "mt", "tower": "mt", "moneytower": "mt", "gm": "gm", "goldmines": "gm", "all": "all", "הכל": "all"}
BONUS_TYPES = {"money": "money", "כסף": "money", "luck": "luck", "מזל": "luck", "mult": "mult", "multiplier": "mult",
               "הכפלה": "mult", "off": "off", "none": "off", "כבוי": "off"}
BONUS_USAGE = "bonusstorm <roulette | mines | mt | gm | all> <@role | money | luck | mult | off>"

def bonus_text(game):
    cfg = DB.get("storm_bonus", {}).get(game) or {"type": STORM_BONUS_DEFAULT[game]}
    k = cfg["type"]
    if k == "role":
        return f"<@&{cfg['role']}> (permanent)"
    return {"money": f"money (bet x{STORM_MONEY_RANGE[0]}-{STORM_MONEY_RANGE[1]})",
            "luck": f"luck x{STORM_LUCK_RANGE[0]}-{STORM_LUCK_RANGE[1]} for {STORM_LUCK_SECONDS // 60} minutes",
            "mult": f"win multiplier x{STORM_MULT_RANGE[0]}-{STORM_MULT_RANGE[1]} for {STORM_MULT_SECONDS // 60} minutes",
            "off": "off"}[k]

@bot.command(name="bonusstorm", aliases=["bonutstorm", "bstorm"], usage=BONUS_USAGE)
async def bonusstorm(ctx, game: str = None, *, what: str = None):
    if ctx.author.id not in OWNER_IDS:
        return
    g = BONUS_GAMES.get((game or "").lower())
    if game is None or g is None:
        rows = "\n".join(f"**{GAME_LABEL[k]}**: {bonus_text(k)}" for k in GAME_LABEL)
        return await ctx.reply(embed=make_embed(ctx.author, f"**Storm bonuses**\n{rows}\n\nUsage: `${BONUS_USAGE}`", BLUE),
                               mention_author=False, allowed_mentions=discord.AllowedMentions.none())
    if ctx.message.role_mentions:
        cfg = {"type": "role", "role": ctx.message.role_mentions[0].id}
    else:
        kind = BONUS_TYPES.get((what or "").strip().lower())
        if kind is None:
            return await reply(ctx, f"Usage: `${BONUS_USAGE}`", RED)
        cfg = {"type": kind}
    for k in (GAME_LABEL if g == "all" else [g]):
        DB.setdefault("storm_bonus", {})[k] = dict(cfg)
    save()
    shown = "all games" if g == "all" else GAME_LABEL[g]
    await ctx.reply(embed=make_embed(ctx.author, f"**{shown}** now gives: {bonus_text(g if g != 'all' else 'roulette')}", GREEN),
                    mention_author=False, allowed_mentions=discord.AllowedMentions.none())
