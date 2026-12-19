"""AI chat module: the bot talks with Claude in chosen rooms.

Loaded after core (uses bot, DB, save, OWNER_IDS, reply, make_embed, fmt, cur, BLUE, GREEN, RED from it).
Needs: pip install anthropic   and the env var ANTHROPIC_API_KEY.
All names here start with ai_ so they never collide with the other modules.
"""
import os, base64, time, asyncio
import anthropic
import discord
from discord.ext import commands

AI_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
AI_KEY = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
AI_MAX_HISTORY = 20          # last messages remembered per channel (kept in memory only, not in the backup)
AI_COOLDOWN = 3              # seconds between AI answers for the same user (protects your API bill)
AI_MAX_IMAGE = 5 * 1024 * 1024
AI_SKIP_PREFIXES = ("$", "s$")   # casino commands are never sent to the AI

AI_MODES = {
    "serious": (
        "You are a smart, helpful assistant inside a Discord server that also has a casino game bot. "
        "Answer in the language the person writes in (usually Hebrew), briefly and clearly."
    ),
    "crazy": (
        "You are a funny, intentionally silly Discord bot. Use slang, tell absurd stories and bad jokes. "
        "If someone asks a truly serious question, still give a correct answer at the end. "
        "Answer in the language the person writes in (usually Hebrew)."
    ),
}

ai_client = anthropic.AsyncAnthropic(api_key=AI_KEY) if AI_KEY else None
ai_histories = {}   # channel id -> [{"role", "content"}]
ai_locks = {}       # channel id -> asyncio.Lock
ai_last = {}        # user id -> time of last answer


def ai_cfg():
    cfg = DB.setdefault("ai", {})
    cfg.setdefault("rooms", [])
    cfg.setdefault("mode", "serious")
    return cfg


def ai_split(text, limit=1900):
    out = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        out.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        out.append(text)
    return out


async def ai_blocks(message, text):
    """Message content for the API: attached images (if any) + the text."""
    blocks = []
    for att in message.attachments:
        ctype = (att.content_type or "").split(";")[0]
        if ctype in ("image/png", "image/jpeg", "image/gif", "image/webp") and att.size <= AI_MAX_IMAGE:
            data = base64.standard_b64encode(await att.read()).decode()
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": ctype, "data": data}})
    line = f"{message.author.display_name}: {text}".strip()
    blocks.append({"type": "text", "text": line})
    return blocks, line + (" [attached an image]" if len(blocks) > 1 else "")


def ai_system(user):
    """Mode prompt + READ-ONLY info about the player's balance (the AI can never change money)."""
    u = user_data(user.id)
    return (
        AI_MODES.get(ai_cfg()["mode"], AI_MODES["serious"])
        + f"\n\nThe person talking to you has {fmt(u['cash'])} {cur()} cash and {fmt(u['bank'])} {cur()} in the bank "
        "in the server's casino. You can talk about this, but you cannot give, take or change any money, "
        "and you must never claim that you did."
    )


async def ai_respond(message, text):
    if ai_client is None:
        return await message.reply("ANTHROPIC_API_KEY is not set.", mention_author=False)
    now = time.monotonic()
    if now - ai_last.get(message.author.id, 0) < AI_COOLDOWN:
        return
    ai_last[message.author.id] = now

    cid = message.channel.id
    lock = ai_locks.setdefault(cid, asyncio.Lock())
    async with lock, message.channel.typing():
        history = ai_histories.setdefault(cid, [])
        blocks, stored = await ai_blocks(message, text)
        msgs = history[-AI_MAX_HISTORY:]
        while msgs and msgs[0]["role"] != "user":
            msgs = msgs[1:]
        msgs = msgs + [{"role": "user", "content": blocks}]
        try:
            resp = await ai_client.messages.create(
                model=AI_MODEL, max_tokens=1500, system=ai_system(message.author), messages=msgs
            )
            answer = "".join(b.text for b in resp.content if b.type == "text").strip() or "..."
        except Exception as ex:
            print("AI error:", repr(ex))
            return await message.reply("Something went wrong with the AI, try again in a moment.", mention_author=False)
        history.append({"role": "user", "content": stored})
        history.append({"role": "assistant", "content": answer})
        ai_histories[cid] = history[-AI_MAX_HISTORY:]

    none = discord.AllowedMentions.none()
    for i, chunk in enumerate(ai_split(answer)):
        if i == 0:
            await message.reply(chunk, mention_author=False, allowed_mentions=none)
        else:
            await message.channel.send(chunk, allowed_mentions=none)


# ---------- free chat in the AI rooms (an extra listener, core's on_message stays untouched) ----------
async def ai_on_message(message):
    if message.author.bot or not message.guild or ai_client is None:
        return
    if message.content.lower().startswith(AI_SKIP_PREFIXES):
        return
    if message.channel.id not in ai_cfg()["rooms"]:
        return
    if not message.content and not message.attachments:
        return
    await loaded.wait()
    await ai_respond(message, message.content)

bot.add_listener(ai_on_message, "on_message")


# ---------- commands ----------
def ai_owner_only():
    async def pred(ctx):
        return ctx.author.id in OWNER_IDS
    return commands.check(pred)


@bot.command(name="aiset")
@ai_owner_only()
async def ai_set_cmd(ctx, channel: discord.TextChannel = None):
    """$aiset [#channel] - turn the AI chat on/off in a room."""
    ch = channel or ctx.channel
    rooms = ai_cfg()["rooms"]
    if ch.id in rooms:
        rooms.remove(ch.id)
        msg = f"AI chat is now **OFF** in {ch.mention}."
    else:
        rooms.append(ch.id)
        msg = f"AI chat is now **ON** in {ch.mention}. Anyone can chat there without a prefix."
    save()
    await reply(ctx, msg, BLUE)


@bot.command(name="aimode")
@ai_owner_only()
async def ai_mode_cmd(ctx, mode: str = None):
    """$aimode serious|crazy - change the AI personality."""
    if mode is None or mode.lower() not in AI_MODES:
        return await reply(ctx, f"Usage: `$aimode {'|'.join(AI_MODES)}` (now: **{ai_cfg()['mode']}**)", RED)
    ai_cfg()["mode"] = mode.lower()
    save()
    await reply(ctx, f"AI mode: **{mode.lower()}**", GREEN)


@bot.command(name="aireset")
@ai_owner_only()
async def ai_reset_cmd(ctx):
    """$aireset - clear the AI memory of this room."""
    ai_histories.pop(ctx.channel.id, None)
    await reply(ctx, "AI memory of this room cleared.", GREEN)


@bot.command(name="ask")
async def ai_ask_cmd(ctx, *, question: str = None):
    """$ask <question> - ask the AI from any allowed room."""
    if not question and not ctx.message.attachments:
        return await reply(ctx, "Usage: `$ask <question>`", RED)
    await ai_respond(ctx.message, question or "")
