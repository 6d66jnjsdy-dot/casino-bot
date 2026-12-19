"""AI chat module: the bot talks with Claude in chosen rooms, and can generate / edit images with Gemini.

Loaded after core (uses bot, DB, save, loaded, OWNER_IDS, reply, user_data, fmt, cur, BLUE, GREEN, RED from it).
Needs: pip install anthropic aiohttp
Env vars: ANTHROPIC_API_KEY (chat), GEMINI_API_KEY (images, optional).
All names here start with ai_ so they never collide with the other modules.
"""
import os, io, base64, time, asyncio
import aiohttp
import anthropic
import discord
from discord.ext import commands

AI_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
AI_KEY = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
GEMINI_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")

AI_MAX_HISTORY = 20          # last messages remembered per channel (in memory only, not in the backup)
AI_COOLDOWN = 3              # seconds between AI answers for the same user (protects your API bill)
AI_IMG_COOLDOWN = 20         # seconds between image generations/edits for the same user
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

AI_TOOLS = [
    {
        "name": "generate_image",
        "description": "Create a brand new image from a text description. Use whenever the user asks to draw, "
                       "create, generate or make a picture.",
        "input_schema": {
            "type": "object",
            "properties": {"prompt": {"type": "string", "description": "Detailed image description, in English."}},
            "required": ["prompt"],
        },
    },
    {
        "name": "edit_image",
        "description": "Edit an existing image. The source is the image attached to the user's message, the image "
                       "in the message they replied to, or the last image created in this room. Use whenever the "
                       "user asks to change, edit, fix, restyle or add/remove something in a picture.",
        "input_schema": {
            "type": "object",
            "properties": {"prompt": {"type": "string", "description": "What to change, in English."}},
            "required": ["prompt"],
        },
    },
]

ai_client = anthropic.AsyncAnthropic(api_key=AI_KEY) if AI_KEY else None
ai_histories = {}   # channel id -> [{"role", "content"}]
ai_locks = {}       # channel id -> asyncio.Lock
ai_last = {}        # user id -> time of last answer
ai_img_last = {}    # user id -> time of last image request
ai_last_img = {}    # channel id -> (bytes, mime) of the last image, so "make it bigger" works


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


def ai_is_image(att):
    ctype = (att.content_type or "").split(";")[0]
    return ctype in ("image/png", "image/jpeg", "image/gif", "image/webp") and att.size <= AI_MAX_IMAGE


async def ai_blocks(message, text):
    """Message content for the API: attached images (if any) + the text."""
    blocks = []
    for att in message.attachments:
        if ai_is_image(att):
            data = base64.standard_b64encode(await att.read()).decode()
            blocks.append({"type": "image", "source": {"type": "base64",
                           "media_type": att.content_type.split(";")[0], "data": data}})
    line = f"{message.author.display_name}: {text}".strip()
    blocks.append({"type": "text", "text": line})
    return blocks, line + (" [attached an image]" if len(blocks) > 1 else "")


def ai_system(user):
    """Mode prompt + READ-ONLY info about the player's balance (the AI can never change money)."""
    u = user_data(user.id)
    s = (
        AI_MODES.get(ai_cfg()["mode"], AI_MODES["serious"])
        + f"\n\nThe person talking to you has {fmt(u['cash'])} {cur()} cash and {fmt(u['bank'])} {cur()} in the bank "
        "in the server's casino. You can talk about this, but you cannot give, take or change any money, "
        "and you must never claim that you did."
    )
    if GEMINI_KEY:
        s += ("\n\nYou can create and edit images with your tools. Use them whenever the user asks for a picture "
              "or to change one. Write the tool prompt in English. After using a tool, add at most one short line.")
    return s


# ---------- image generation / editing (Gemini REST API) ----------
async def ai_gemini(prompt, src=None):
    """Returns (bytes, mime). src = (bytes, mime) of the image to edit, or None to generate from scratch."""
    parts = [{"text": prompt}]
    if src:
        parts.insert(0, {"inlineData": {"mimeType": src[1], "data": base64.b64encode(src[0]).decode()}})
    body = {"contents": [{"parts": parts}], "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as s:
        async with s.post(url, json=body, headers={"x-goog-api-key": GEMINI_KEY}) as r:
            data = await r.json(content_type=None)
            if r.status != 200:
                raise RuntimeError((data.get("error") or {}).get("message") or f"HTTP {r.status}")
    for cand in data.get("candidates") or []:
        for p in (cand.get("content") or {}).get("parts") or []:
            inl = p.get("inlineData") or p.get("inline_data")
            if inl and inl.get("data"):
                return base64.b64decode(inl["data"]), inl.get("mimeType") or inl.get("mime_type") or "image/png"
    raise RuntimeError("no image returned (the request was probably blocked by the safety filter)")


async def ai_find_source(message):
    """The image to edit: attached to this message, else in the replied-to message, else the last one in this room."""
    for att in message.attachments:
        if ai_is_image(att):
            return await att.read(), att.content_type.split(";")[0]
    ref = message.reference.resolved if message.reference else None
    if isinstance(ref, discord.Message):
        for att in ref.attachments:
            if ai_is_image(att):
                return await att.read(), att.content_type.split(";")[0]
    return ai_last_img.get(message.channel.id)


async def ai_run_tool(message, name, args, files):
    """Runs one tool call; the picture is added to `files`, the returned text goes back to Claude."""
    if not GEMINI_KEY:
        return "Image tools are not configured."
    now = time.monotonic()
    wait = AI_IMG_COOLDOWN - (now - ai_img_last.get(message.author.id, 0))
    if wait > 0:
        return f"The user must wait {int(wait) + 1} more seconds before the next image. Tell them."
    ai_img_last[message.author.id] = now
    prompt = str(args.get("prompt", ""))[:2000]
    src = None
    if name == "edit_image":
        src = await ai_find_source(message)
        if not src:
            return "There is no image to edit. Ask the user to attach an image or reply to one."
    try:
        data, mime = await ai_gemini(prompt, src)
    except Exception as ex:
        print("Gemini error:", repr(ex))
        return f"Image failed: {ex}. Tell the user briefly."
    ext = mime.split("/")[-1].replace("jpeg", "jpg")
    files.append(discord.File(io.BytesIO(data), filename=f"image.{ext}"))
    ai_last_img[message.channel.id] = (data, mime)
    return "Done. The image is attached to your reply automatically."


# ---------- the answer ----------
async def ai_respond(message, text):
    if ai_client is None:
        return await message.reply("ANTHROPIC_API_KEY is not set.", mention_author=False)
    now = time.monotonic()
    if now - ai_last.get(message.author.id, 0) < AI_COOLDOWN:
        return
    ai_last[message.author.id] = now

    cid = message.channel.id
    lock = ai_locks.setdefault(cid, asyncio.Lock())
    files = []
    async with lock, message.channel.typing():
        history = ai_histories.setdefault(cid, [])
        blocks, stored = await ai_blocks(message, text)
        msgs = history[-AI_MAX_HISTORY:]
        while msgs and msgs[0]["role"] != "user":
            msgs = msgs[1:]
        msgs = msgs + [{"role": "user", "content": blocks}]
        kw = {"tools": AI_TOOLS} if GEMINI_KEY else {}
        answer = ""
        try:
            for _ in range(3):   # at most 3 rounds of tool use
                resp = await ai_client.messages.create(
                    model=AI_MODEL, max_tokens=1500, system=ai_system(message.author), messages=msgs, **kw
                )
                answer = "".join(b.text for b in resp.content if b.type == "text").strip()
                if resp.stop_reason != "tool_use":
                    break
                results = []
                for b in resp.content:
                    if b.type == "tool_use":
                        out = await ai_run_tool(message, b.name, b.input, files)
                        results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
                msgs.append({"role": "assistant", "content": resp.content})
                msgs.append({"role": "user", "content": results})
        except Exception as ex:
            print("AI error:", repr(ex))
            return await message.reply("Something went wrong with the AI, try again in a moment.", mention_author=False)
        if not answer and not files:
            answer = "..."
        history.append({"role": "user", "content": stored})
        history.append({"role": "assistant", "content": (answer + (" [sent an image]" if files else "")).strip()})
        ai_histories[cid] = history[-AI_MAX_HISTORY:]

    none = discord.AllowedMentions.none()
    chunks = ai_split(answer) or [None]
    for i, chunk in enumerate(chunks):
        extra = {"files": files} if (i == 0 and files) else {}
        if i == 0:
            await message.reply(chunk, mention_author=False, allowed_mentions=none, **extra)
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
    ai_last_img.pop(ctx.channel.id, None)
    await reply(ctx, "AI memory of this room cleared.", GREEN)


@bot.command(name="ask")
async def ai_ask_cmd(ctx, *, question: str = None):
    """$ask <question> - ask the AI from any allowed room (can also create / edit images)."""
    if not question and not ctx.message.attachments:
        return await reply(ctx, "Usage: `$ask <question>`", RED)
    await ai_respond(ctx.message, question or "")
