import discord
from discord.ext import commands, tasks
from discord import app_commands
import sqlite3
from datetime import datetime, timezone
from typing import Optional

# =========================
#        الإعدادات
# =========================

import os
TOKEN = os.getenv("TOKEN")
GUILD_ID = 1377936859438780416  # ايدي السيرفر

# الرتب
STAFF_ROLE_ID = 1472547226826965023       # رتبة الإدارة اللي تراجع التقديمات
SUPPORT_ROLE_ID = 1471545868456034416     # رتبة الدعم الفني
ACCEPT_ROLE_ID = 1483724060012707882      # رتبة تنعطى عند قبول التقديم

# أسماء الرومات للإعداد التلقائي
APPLICATION_CHANNEL_NAME = "التقديمات"
LOG_CHANNEL_NAME = "log"
WEEKLY_REPORT_CHANNEL_NAME = "weekly-support-report"

# الرومات الصوتية التي ينحسب فيها وقت الدعم فقط
SUPPORT_VOICE_CHANNEL_IDS = [
    1477761533504127026,
    1477761537665142946,
    1477761540341108957,
    1477761543100960891,
    1477761545797632204,
    1477761548083527753,
    1477761549249810623,
    1477761551896150036,
    1477761556224675931,
    1477761559978836004
]

# التقرير الأسبوعي
# Monday = 0
WEEKLY_REPORT_WEEKDAY = 0
WEEKLY_REPORT_HOUR = 12
WEEKLY_REPORT_MINUTE = 0

DB_FILE = "pro_system_v2.db"

READY_REJECT_REASONS = [
    "العمر غير مناسب",
    "الخبرة غير كافية",
    "التفاعل ضعيف",
    "الردود غير مناسبة",
    "البيانات غير مكتملة",
    "لا يوجد احتياج حاليًا",
]

# =========================
#       إعداد البوت
# =========================

intents = discord.Intents.default()
intents.members = True
intents.guilds = True
intents.voice_states = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree

# user_id -> {"start": timestamp, "channel_id": int}
active_sessions = {}

# =========================
#       قاعدة البيانات
# =========================

def db():
    return sqlite3.connect(DB_FILE)

def init_db():
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS config (
            guild_id INTEGER PRIMARY KEY,
            application_channel_id INTEGER DEFAULT 0,
            log_channel_id INTEGER DEFAULT 0,
            weekly_report_channel_id INTEGER DEFAULT 0,
            last_weekly_report_key TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS support_hours (
            user_id INTEGER PRIMARY KEY,
            total_seconds INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS support_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT NOT NULL,
            duration_seconds INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            message_id INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            submitted_at TEXT,
            reviewer_id INTEGER DEFAULT 0,
            reviewer_note TEXT DEFAULT ''
        )
    """)

    conn.commit()
    conn.close()

def ensure_guild_config(guild_id: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT guild_id FROM config WHERE guild_id = ?", (guild_id,))
    row = cur.fetchone()

    if not row:
        cur.execute(
            """
            INSERT INTO config (
                guild_id,
                application_channel_id,
                log_channel_id,
                weekly_report_channel_id,
                last_weekly_report_key
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (guild_id, 0, 0, 0, "")
        )
        conn.commit()

    conn.close()

def set_config_value(guild_id: int, key: str, value):
    conn = db()
    cur = conn.cursor()
    query = f"UPDATE config SET {key} = ? WHERE guild_id = ?"
    cur.execute(query, (value, guild_id))
    conn.commit()
    conn.close()

def get_config(guild_id: int):
    ensure_guild_config(guild_id)
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT application_channel_id, log_channel_id, weekly_report_channel_id, last_weekly_report_key
        FROM config
        WHERE guild_id = ?
    """, (guild_id,))
    row = cur.fetchone()
    conn.close()

    if not row:
        return 0, 0, 0, ""

    return row[0], row[1], row[2], row[3]

def add_support_seconds(user_id: int, seconds: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT total_seconds FROM support_hours WHERE user_id = ?", (user_id,))
    row = cur.fetchone()

    if row:
        cur.execute(
            "UPDATE support_hours SET total_seconds = total_seconds + ? WHERE user_id = ?",
            (int(seconds), user_id)
        )
    else:
        cur.execute(
            "INSERT INTO support_hours (user_id, total_seconds) VALUES (?, ?)",
            (user_id, int(seconds))
        )

    conn.commit()
    conn.close()

def subtract_support_seconds(user_id: int, seconds: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT total_seconds FROM support_hours WHERE user_id = ?", (user_id,))
    row = cur.fetchone()

    current = row[0] if row else 0
    new_total = max(0, current - int(seconds))

    if row:
        cur.execute("UPDATE support_hours SET total_seconds = ? WHERE user_id = ?", (new_total, user_id))
    else:
        cur.execute("INSERT INTO support_hours (user_id, total_seconds) VALUES (?, 0)", (user_id,))

    conn.commit()
    conn.close()

def get_support_seconds(user_id: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT total_seconds FROM support_hours WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else 0

def reset_support_seconds(user_id: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT total_seconds FROM support_hours WHERE user_id = ?", (user_id,))
    row = cur.fetchone()

    if row:
        cur.execute("UPDATE support_hours SET total_seconds = 0 WHERE user_id = ?", (user_id,))
    else:
        cur.execute("INSERT INTO support_hours (user_id, total_seconds) VALUES (?, 0)", (user_id,))

    conn.commit()
    conn.close()

def get_top_support(limit=10):
    conn = db()
    cur = conn.cursor()
    cur.execute(
        "SELECT user_id, total_seconds FROM support_hours ORDER BY total_seconds DESC LIMIT ?",
        (limit,)
    )
    rows = cur.fetchall()
    conn.close()
    return rows

def create_support_session(user_id: int, channel_id: int, started_at_iso: str, ended_at_iso: str, duration_seconds: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO support_sessions (user_id, channel_id, started_at, ended_at, duration_seconds)
        VALUES (?, ?, ?, ?, ?)
    """, (user_id, channel_id, started_at_iso, ended_at_iso, int(duration_seconds)))
    conn.commit()
    conn.close()

def get_weekly_top_support(limit=10):
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        SELECT user_id, COALESCE(SUM(duration_seconds), 0) AS total
        FROM support_sessions
        WHERE strftime('%Y-%W', ended_at) = strftime('%Y-%W', 'now')
        GROUP BY user_id
        ORDER BY total DESC
        LIMIT ?
    """, (limit,))

    rows = cur.fetchall()
    conn.close()
    return rows

def get_weekly_total_seconds():
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT COALESCE(SUM(duration_seconds), 0)
        FROM support_sessions
        WHERE strftime('%Y-%W', ended_at) = strftime('%Y-%W', 'now')
    """)
    row = cur.fetchone()
    conn.close()
    return row[0] if row else 0

def get_weekly_sessions_count():
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT COUNT(*)
        FROM support_sessions
        WHERE strftime('%Y-%W', ended_at) = strftime('%Y-%W', 'now')
    """)
    row = cur.fetchone()
    conn.close()
    return row[0] if row else 0

def get_total_pending_applications():
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM applications WHERE status = 'pending'")
    row = cur.fetchone()
    conn.close()
    return row[0] if row else 0

def count_applications_by_status(status: str):
    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM applications WHERE status = ?", (status,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else 0

def user_has_pending_application(user_id: int):
    conn = db()
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM applications WHERE user_id = ? AND status = 'pending' ORDER BY id DESC LIMIT 1",
        (user_id,)
    )
    row = cur.fetchone()
    conn.close()
    return row is not None

def create_application(user_id: int):
    conn = db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO applications (user_id, submitted_at) VALUES (?, ?)",
        (user_id, datetime.now(timezone.utc).isoformat())
    )
    app_id = cur.lastrowid
    conn.commit()
    conn.close()
    return app_id

def set_application_message(app_id: int, message_id: int):
    conn = db()
    cur = conn.cursor()
    cur.execute("UPDATE applications SET message_id = ? WHERE id = ?", (message_id, app_id))
    conn.commit()
    conn.close()

def update_application_status_by_message(message_id: int, status: str, reviewer_id: int, note: str = ""):
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        UPDATE applications
        SET status = ?, reviewer_id = ?, reviewer_note = ?
        WHERE message_id = ? AND status = 'pending'
    """, (status, reviewer_id, note, message_id))
    conn.commit()
    conn.close()

# =========================
#       أدوات مساعدة
# =========================

def is_staff(member: discord.Member):
    return any(role.id == STAFF_ROLE_ID for role in member.roles)

def has_support_role(member: discord.Member):
    return any(role.id == SUPPORT_ROLE_ID for role in member.roles)

def in_tracked_voice(channel):
    if channel is None:
        return False
    return channel.id in SUPPORT_VOICE_CHANNEL_IDS

def format_seconds(seconds: int):
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    return f"{hours} ساعة و {minutes} دقيقة و {secs} ثانية"

def hm_to_seconds(hours: int, minutes: int):
    return max(0, (hours * 3600) + (minutes * 60))

async def send_log(guild: discord.Guild, title: str, description: str, color=discord.Color.blurple()):
    _, log_channel_id, _, _ = get_config(guild.id)

    if not log_channel_id:
        return

    channel = guild.get_channel(log_channel_id)
    if not channel:
        return

    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now(timezone.utc)
    )
    await channel.send(embed=embed)

def get_current_week_key():
    now = datetime.now(timezone.utc)
    iso_year, iso_week, _ = now.isocalendar()
    return f"{iso_year}-W{iso_week}"

# =========================
#       مودال التقديم
# =========================

class ApplicationModal(discord.ui.Modal, title="تقديم إدارة"):
    real_name = discord.ui.TextInput(label="اسمك", placeholder="اكتب اسمك", max_length=50)
    age = discord.ui.TextInput(label="عمرك", placeholder="اكتب عمرك", max_length=3)
    experience = discord.ui.TextInput(
        label="خبراتك",
        placeholder="اذكر خبراتك بالإدارة",
        style=discord.TextStyle.paragraph,
        max_length=500
    )
    reason = discord.ui.TextInput(
        label="ليش تختارك الإدارة؟",
        placeholder="اكتب السبب",
        style=discord.TextStyle.paragraph,
        max_length=500
    )
    activity = discord.ui.TextInput(
        label="كم ساعة تقدر تتواجد يوميًا؟",
        placeholder="مثال: 4 ساعات",
        max_length=50
    )

    async def on_submit(self, interaction: discord.Interaction):
        if user_has_pending_application(interaction.user.id):
            await interaction.response.send_message(
                "عندك تقديم مفتوح بالفعل، انتظر تتم مراجعته.",
                ephemeral=True
            )
            return

        application_channel_id, _, _, _ = get_config(interaction.guild.id)
        if not application_channel_id:
            await interaction.response.send_message(
                "روم التقديمات غير مضبوط. شغل أول أمر /اعداد_احترافي",
                ephemeral=True
            )
            return

        app_channel = interaction.guild.get_channel(application_channel_id)
        if not app_channel:
            await interaction.response.send_message(
                "روم التقديمات غير موجود أو غير مضبوط.",
                ephemeral=True
            )
            return

        app_id = create_application(interaction.user.id)

        embed = discord.Embed(
            title=f"تقديم إدارة #{app_id}",
            description="استخدم الأزرار بالأسفل للمراجعة.",
            color=discord.Color.gold(),
            timestamp=datetime.now(timezone.utc)
        )
        embed.add_field(name="المتقدم", value=f"{interaction.user.mention}\n`{interaction.user.id}`", inline=False)
        embed.add_field(name="الاسم", value=self.real_name.value, inline=False)
        embed.add_field(name="العمر", value=self.age.value, inline=False)
        embed.add_field(name="الخبرات", value=self.experience.value, inline=False)
        embed.add_field(name="سبب التقديم", value=self.reason.value, inline=False)
        embed.add_field(name="التواجد اليومي", value=self.activity.value, inline=False)
        embed.add_field(name="الحالة", value="قيد المراجعة", inline=False)
        embed.set_thumbnail(url=interaction.user.display_avatar.url)

        view = ReviewApplicationView(applicant_id=interaction.user.id)
        msg = await app_channel.send(embed=embed, view=view)
        set_application_message(app_id, msg.id)

        await interaction.response.send_message("تم إرسال تقديمك بنجاح.", ephemeral=True)

        await send_log(
            interaction.guild,
            "تقديم جديد",
            f"تم إرسال تقديم جديد من {interaction.user.mention}",
            discord.Color.green()
        )

# =========================
#       رفض يدوي
# =========================

class RejectReasonModal(discord.ui.Modal, title="رفض التقديم"):
    reject_reason = discord.ui.TextInput(
        label="سبب الرفض",
        placeholder="اكتب سبب الرفض هنا",
        style=discord.TextStyle.paragraph,
        max_length=300
    )

    def __init__(self, applicant_id: int):
        super().__init__()
        self.applicant_id = applicant_id

    async def on_submit(self, interaction: discord.Interaction):
        await process_rejection(interaction, self.applicant_id, str(self.reject_reason.value))

# =========================
#       رفض جاهز
# =========================

class RejectPresetSelect(discord.ui.Select):
    def __init__(self, applicant_id: int):
        self.applicant_id = applicant_id
        options = [discord.SelectOption(label=r, value=r) for r in READY_REJECT_REASONS]
        super().__init__(
            placeholder="اختر سبب الرفض الجاهز",
            min_values=1,
            max_values=1,
            options=options
        )

    async def callback(self, interaction: discord.Interaction):
        await process_rejection(interaction, self.applicant_id, self.values[0])

class RejectPresetView(discord.ui.View):
    def __init__(self, applicant_id: int):
        super().__init__(timeout=60)
        self.add_item(RejectPresetSelect(applicant_id))

async def process_rejection(interaction: discord.Interaction, applicant_id: int, reason: str):
    if not is_staff(interaction.user):
        if not interaction.response.is_done():
            await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        else:
            await interaction.followup.send("ما عندك صلاحية.", ephemeral=True)
        return

    member = interaction.guild.get_member(applicant_id)

    target_message = interaction.message
    if target_message is None:
        if not interaction.response.is_done():
            await interaction.response.send_message("تعذر العثور على رسالة التقديم.", ephemeral=True)
        else:
            await interaction.followup.send("تعذر العثور على رسالة التقديم.", ephemeral=True)
        return

    old_embed = target_message.embeds[0]
    old_embed.color = discord.Color.red()
    old_embed.add_field(name="تمت المراجعة", value=f"مرفوض بواسطة {interaction.user.mention}", inline=False)
    old_embed.add_field(name="سبب الرفض", value=reason, inline=False)

    await target_message.edit(embed=old_embed, view=None)
    update_application_status_by_message(target_message.id, "rejected", interaction.user.id, reason)

    if member:
        try:
            dm_embed = discord.Embed(
                title="نتيجة تقديم الإدارة",
                description="تم رفض تقديمك.",
                color=discord.Color.red()
            )
            dm_embed.add_field(name="السبب", value=reason, inline=False)
            await member.send(embed=dm_embed)
        except Exception:
            pass

    if not interaction.response.is_done():
        await interaction.response.send_message("تم رفض التقديم.", ephemeral=True)
    else:
        await interaction.followup.send("تم رفض التقديم.", ephemeral=True)

    await send_log(
        interaction.guild,
        "رفض تقديم",
        f"تم رفض تقديم <@{applicant_id}> بواسطة {interaction.user.mention}\nالسبب: {reason}",
        discord.Color.red()
    )

# =========================
#     مراجعة التقديم
# =========================

class ReviewApplicationView(discord.ui.View):
    def __init__(self, applicant_id: int):
        super().__init__(timeout=None)
        self.applicant_id = applicant_id

    @discord.ui.button(label="قبول", style=discord.ButtonStyle.success, emoji="✅", custom_id="pro_accept_application_v2")
    async def accept_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
            return

        member = interaction.guild.get_member(self.applicant_id)

        if member and ACCEPT_ROLE_ID != 0:
            role = interaction.guild.get_role(ACCEPT_ROLE_ID)
            if role:
                try:
                    await member.add_roles(role, reason="قبول تقديم الإدارة")
                except Exception:
                    pass

        old_embed = interaction.message.embeds[0]
        old_embed.color = discord.Color.green()
        old_embed.add_field(name="تمت المراجعة", value=f"مقبول بواسطة {interaction.user.mention}", inline=False)

        await interaction.message.edit(embed=old_embed, view=None)
        update_application_status_by_message(interaction.message.id, "accepted", interaction.user.id, "accepted")

        if member:
            try:
                dm_embed = discord.Embed(
                    title="نتيجة تقديم الإدارة",
                    description="تم قبول تقديمك، مبروك.",
                    color=discord.Color.green()
                )
                if ACCEPT_ROLE_ID != 0:
                    dm_embed.add_field(name="الرتبة", value=f"<@&{ACCEPT_ROLE_ID}>", inline=False)
                await member.send(embed=dm_embed)
            except Exception:
                pass

        await interaction.response.send_message("تم قبول التقديم.", ephemeral=True)

        await send_log(
            interaction.guild,
            "قبول تقديم",
            f"تم قبول تقديم <@{self.applicant_id}> بواسطة {interaction.user.mention}",
            discord.Color.green()
        )

    @discord.ui.button(label="رفض جاهز", style=discord.ButtonStyle.secondary, emoji="📋", custom_id="pro_reject_preset_v2")
    async def reject_preset_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
            return

        await interaction.response.send_message(
            "اختر سبب الرفض:",
            view=RejectPresetView(self.applicant_id),
            ephemeral=True
        )

    @discord.ui.button(label="رفض يدوي", style=discord.ButtonStyle.danger, emoji="✍️", custom_id="pro_reject_manual_v2")
    async def reject_manual_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
            return

        await interaction.response.send_modal(RejectReasonModal(self.applicant_id))

# =========================
#      بنل التقديم
# =========================

class ApplicationPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="تقديم إدارة", style=discord.ButtonStyle.primary, emoji="📝", custom_id="open_pro_application_v2")
    async def apply_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ApplicationModal())

# =========================
#      ساعات الدعم
# =========================

@bot.event
async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
    if member.bot:
        return

    if not has_support_role(member):
        return

    before_valid = in_tracked_voice(before.channel)
    after_valid = in_tracked_voice(after.channel)

    user_id = member.id

    if not before_valid and after_valid:
        active_sessions[user_id] = {
            "start": datetime.now(timezone.utc).timestamp(),
            "channel_id": after.channel.id
        }
        await send_log(
            member.guild,
            "بدء جلسة دعم",
            f"{member.mention} بدأ احتساب الوقت في روم الدعم.",
            discord.Color.blue()
        )

    elif before_valid and not after_valid:
        if user_id in active_sessions:
            session = active_sessions.pop(user_id)
            start_ts = session["start"]
            channel_id = session["channel_id"]

            end_dt = datetime.now(timezone.utc)
            start_dt = datetime.fromtimestamp(start_ts, tz=timezone.utc)
            seconds = int(end_dt.timestamp() - start_ts)

            add_support_seconds(user_id, seconds)
            create_support_session(
                user_id=user_id,
                channel_id=channel_id,
                started_at_iso=start_dt.isoformat(),
                ended_at_iso=end_dt.isoformat(),
                duration_seconds=seconds
            )

            await send_log(
                member.guild,
                "انتهاء جلسة دعم",
                f"{member.mention} أنهى الجلسة.\nالمدة: **{format_seconds(seconds)}**",
                discord.Color.orange()
            )

    elif before_valid and after_valid:
        if user_id not in active_sessions:
            active_sessions[user_id] = {
                "start": datetime.now(timezone.utc).timestamp(),
                "channel_id": after.channel.id
            }
        else:
            active_sessions[user_id]["channel_id"] = after.channel.id

@tasks.loop(minutes=1)
async def backup_active_sessions():
    now = datetime.now(timezone.utc).timestamp()

    for user_id, session in list(active_sessions.items()):
        elapsed = int(now - session["start"])
        if elapsed >= 60:
            add_support_seconds(user_id, elapsed)
            active_sessions[user_id]["start"] = datetime.now(timezone.utc).timestamp()

@tasks.loop(minutes=1)
async def weekly_report_loop():
    guild = bot.get_guild(GUILD_ID)
    if not guild:
        return

    now = datetime.now(timezone.utc)
    if now.weekday() != WEEKLY_REPORT_WEEKDAY:
        return

    if now.hour != WEEKLY_REPORT_HOUR or now.minute != WEEKLY_REPORT_MINUTE:
        return

    _, _, weekly_report_channel_id, last_report_key = get_config(guild.id)
    if not weekly_report_channel_id:
        return

    current_week_key = get_current_week_key()
    if last_report_key == current_week_key:
        return

    channel = guild.get_channel(weekly_report_channel_id)
    if not channel:
        return

    weekly_rows = get_weekly_top_support(10)
    weekly_total = get_weekly_total_seconds()
    weekly_sessions = get_weekly_sessions_count()

    if not weekly_rows:
        embed = discord.Embed(
            title="التقرير الأسبوعي للدعم",
            description="ما فيه بيانات هذا الأسبوع.",
            color=discord.Color.blurple(),
            timestamp=now
        )
        await channel.send(embed=embed)
        set_config_value(guild.id, "last_weekly_report_key", current_week_key)
        return

    desc = ""
    for i, (uid, sec) in enumerate(weekly_rows, start=1):
        member = guild.get_member(uid)
        name = member.mention if member else f"`{uid}`"
        desc += f"**{i}.** {name} — {format_seconds(sec)}\n"

    embed = discord.Embed(
        title="التقرير الأسبوعي للدعم الفني",
        description=desc,
        color=discord.Color.gold(),
        timestamp=now
    )
    embed.add_field(name="إجمالي ساعات الأسبوع", value=format_seconds(weekly_total), inline=False)
    embed.add_field(name="عدد الجلسات", value=str(weekly_sessions), inline=False)

    await channel.send(embed=embed)
    set_config_value(guild.id, "last_weekly_report_key", current_week_key)

# =========================
#      أوامر السلاش
# =========================

@tree.command(name="اعداد_احترافي", description="إعداد تلقائي لرومات النظام", guild=discord.Object(id=GUILD_ID))
async def setup_pro(interaction: discord.Interaction):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    guild = interaction.guild
    ensure_guild_config(guild.id)

    app_channel = discord.utils.get(guild.text_channels, name=APPLICATION_CHANNEL_NAME)
    log_channel = discord.utils.get(guild.text_channels, name=LOG_CHANNEL_NAME)
    report_channel = discord.utils.get(guild.text_channels, name=WEEKLY_REPORT_CHANNEL_NAME)

    if app_channel is None:
        app_channel = await guild.create_text_channel(APPLICATION_CHANNEL_NAME, reason="إعداد نظام التقديم")

    if log_channel is None:
        log_channel = await guild.create_text_channel(LOG_CHANNEL_NAME, reason="إعداد نظام اللوق")

    if report_channel is None:
        report_channel = await guild.create_text_channel(WEEKLY_REPORT_CHANNEL_NAME, reason="إعداد التقارير الأسبوعية")

    set_config_value(guild.id, "application_channel_id", app_channel.id)
    set_config_value(guild.id, "log_channel_id", log_channel.id)
    set_config_value(guild.id, "weekly_report_channel_id", report_channel.id)

    embed = discord.Embed(title="تم الإعداد الاحترافي", color=discord.Color.green())
    embed.add_field(name="روم التقديمات", value=app_channel.mention, inline=False)
    embed.add_field(name="روم اللوق", value=log_channel.mention, inline=False)
    embed.add_field(name="روم التقرير الأسبوعي", value=report_channel.mention, inline=False)

    await interaction.response.send_message(embed=embed, ephemeral=True)

@tree.command(name="ارسال_بنل_التقديم", description="إرسال بنل التقديم", guild=discord.Object(id=GUILD_ID))
async def send_application_panel(interaction: discord.Interaction):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    application_channel_id, _, _, _ = get_config(interaction.guild.id)
    if not application_channel_id:
        await interaction.response.send_message("شغل أول أمر /اعداد_احترافي", ephemeral=True)
        return

    embed = discord.Embed(
        title="التقديم على الإدارة",
        description="اضغط الزر تحت وعب النموذج.",
        color=discord.Color.blurple()
    )
    embed.set_footer(text="يمنع تكرار التقديم إذا عندك طلب مفتوح")

    await interaction.channel.send(embed=embed, view=ApplicationPanelView())
    await interaction.response.send_message("تم إرسال بنل التقديم.", ephemeral=True)

@tree.command(name="ساعاتي", description="عرض ساعاتك في الدعم الفني", guild=discord.Object(id=GUILD_ID))
async def my_hours(interaction: discord.Interaction):
    total = get_support_seconds(interaction.user.id)
    if interaction.user.id in active_sessions:
        total += int(datetime.now(timezone.utc).timestamp() - active_sessions[interaction.user.id]["start"])

    embed = discord.Embed(
        title="ساعاتك",
        description=f"إجمالي وقتك: **{format_seconds(total)}**",
        color=discord.Color.green()
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)

@tree.command(name="ساعات_عضو", description="عرض ساعات عضو", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(member="اختر العضو")
async def member_hours(interaction: discord.Interaction, member: discord.Member):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    total = get_support_seconds(member.id)
    if member.id in active_sessions:
        total += int(datetime.now(timezone.utc).timestamp() - active_sessions[member.id]["start"])

    embed = discord.Embed(
        title="ساعات عضو",
        description=f"{member.mention}\nالإجمالي: **{format_seconds(total)}**",
        color=discord.Color.blue()
    )
    await interaction.response.send_message(embed=embed)

@tree.command(name="توب_الدعم", description="أفضل أعضاء الدعم بالساعات", guild=discord.Object(id=GUILD_ID))
async def top_support(interaction: discord.Interaction):
    rows = get_top_support(10)

    merged = {uid: sec for uid, sec in rows}
    for uid, session in active_sessions.items():
        merged[uid] = merged.get(uid, 0) + int(datetime.now(timezone.utc).timestamp() - session["start"])

    if not merged:
        await interaction.response.send_message("ما فيه بيانات حالياً.", ephemeral=True)
        return

    sorted_users = sorted(merged.items(), key=lambda x: x[1], reverse=True)[:10]

    desc = ""
    for i, (uid, sec) in enumerate(sorted_users, start=1):
        member = interaction.guild.get_member(uid)
        name = member.mention if member else f"`{uid}`"
        desc += f"**{i}.** {name} — {format_seconds(sec)}\n"

    embed = discord.Embed(
        title="توب الدعم الفني",
        description=desc,
        color=discord.Color.gold()
    )
    await interaction.response.send_message(embed=embed)

@tree.command(name="التوب_الاسبوعي", description="أفضل أعضاء الدعم هذا الأسبوع", guild=discord.Object(id=GUILD_ID))
async def weekly_top(interaction: discord.Interaction):
    rows = get_weekly_top_support(10)

    if not rows:
        await interaction.response.send_message("ما فيه بيانات أسبوعية حالياً.", ephemeral=True)
        return

    desc = ""
    for i, (uid, sec) in enumerate(rows, start=1):
        member = interaction.guild.get_member(uid)
        name = member.mention if member else f"`{uid}`"
        desc += f"**{i}.** {name} — {format_seconds(sec)}\n"

    embed = discord.Embed(
        title="التوب الأسبوعي للدعم الفني",
        description=desc,
        color=discord.Color.brand_green()
    )
    embed.add_field(name="إجمالي الأسبوع", value=format_seconds(get_weekly_total_seconds()), inline=False)
    await interaction.response.send_message(embed=embed)

@tree.command(name="تصفير_ساعات", description="تصفير ساعات عضو", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(member="اختر العضو")
async def reset_hours_command(interaction: discord.Interaction, member: discord.Member):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    reset_support_seconds(member.id)
    if member.id in active_sessions:
        active_sessions[member.id]["start"] = datetime.now(timezone.utc).timestamp()

    await interaction.response.send_message(f"تم تصفير ساعات {member.mention}", ephemeral=True)

    await send_log(
        interaction.guild,
        "تصفير ساعات",
        f"{interaction.user.mention} صفّر ساعات {member.mention}",
        discord.Color.red()
    )

@tree.command(name="اضافة_ساعات", description="إضافة ساعات لعضو", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(member="اختر العضو", hours="عدد الساعات", minutes="عدد الدقائق")
async def add_hours_command(interaction: discord.Interaction, member: discord.Member, hours: int, minutes: int = 0):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    seconds = hm_to_seconds(hours, minutes)
    if seconds <= 0:
        await interaction.response.send_message("حط وقت صحيح.", ephemeral=True)
        return

    add_support_seconds(member.id, seconds)

    await interaction.response.send_message(
        f"تمت إضافة **{format_seconds(seconds)}** إلى {member.mention}",
        ephemeral=True
    )

    await send_log(
        interaction.guild,
        "إضافة ساعات",
        f"{interaction.user.mention} أضاف {format_seconds(seconds)} إلى {member.mention}",
        discord.Color.green()
    )

@tree.command(name="خصم_ساعات", description="خصم ساعات من عضو", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(member="اختر العضو", hours="عدد الساعات", minutes="عدد الدقائق")
async def subtract_hours_command(interaction: discord.Interaction, member: discord.Member, hours: int, minutes: int = 0):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    seconds = hm_to_seconds(hours, minutes)
    if seconds <= 0:
        await interaction.response.send_message("حط وقت صحيح.", ephemeral=True)
        return

    subtract_support_seconds(member.id, seconds)

    await interaction.response.send_message(
        f"تم خصم **{format_seconds(seconds)}** من {member.mention}",
        ephemeral=True
    )

    await send_log(
        interaction.guild,
        "خصم ساعات",
        f"{interaction.user.mention} خصم {format_seconds(seconds)} من {member.mention}",
        discord.Color.orange()
    )

@tree.command(name="لوحة_الاحصائيات", description="لوحة إحصائيات للإدارة", guild=discord.Object(id=GUILD_ID))
async def dashboard(interaction: discord.Interaction):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    pending = get_total_pending_applications()
    accepted = count_applications_by_status("accepted")
    rejected = count_applications_by_status("rejected")
    weekly_total = get_weekly_total_seconds()
    weekly_sessions = get_weekly_sessions_count()
    active_now = len(active_sessions)

    embed = discord.Embed(
        title="لوحة الإحصائيات",
        color=discord.Color.purple(),
        timestamp=datetime.now(timezone.utc)
    )
    embed.add_field(name="طلبات قيد المراجعة", value=str(pending), inline=True)
    embed.add_field(name="طلبات مقبولة", value=str(accepted), inline=True)
    embed.add_field(name="طلبات مرفوضة", value=str(rejected), inline=True)
    embed.add_field(name="إجمالي هذا الأسبوع", value=format_seconds(weekly_total), inline=False)
    embed.add_field(name="جلسات هذا الأسبوع", value=str(weekly_sessions), inline=True)
    embed.add_field(name="جلسات نشطة الآن", value=str(active_now), inline=True)

    weekly_rows = get_weekly_top_support(3)
    if weekly_rows:
        desc = ""
        for i, (uid, sec) in enumerate(weekly_rows, start=1):
            member = interaction.guild.get_member(uid)
            name = member.mention if member else f"`{uid}`"
            desc += f"**{i}.** {name} — {format_seconds(sec)}\n"
        embed.add_field(name="أفضل 3 هذا الأسبوع", value=desc, inline=False)

    await interaction.response.send_message(embed=embed, ephemeral=True)

@tree.command(name="ارسال_التقرير_الاسبوعي", description="إرسال التقرير الأسبوعي الآن", guild=discord.Object(id=GUILD_ID))
async def send_weekly_now(interaction: discord.Interaction):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    _, _, weekly_report_channel_id, _ = get_config(interaction.guild.id)
    if not weekly_report_channel_id:
        await interaction.response.send_message("شغل /اعداد_احترافي أولًا.", ephemeral=True)
        return

    channel = interaction.guild.get_channel(weekly_report_channel_id)
    if not channel:
        await interaction.response.send_message("روم التقرير الأسبوعي غير موجود.", ephemeral=True)
        return

    rows = get_weekly_top_support(10)
    weekly_total = get_weekly_total_seconds()
    weekly_sessions = get_weekly_sessions_count()

    if not rows:
        embed = discord.Embed(
            title="التقرير الأسبوعي للدعم",
            description="ما فيه بيانات هذا الأسبوع.",
            color=discord.Color.blurple(),
            timestamp=datetime.now(timezone.utc)
        )
        await channel.send(embed=embed)
        await interaction.response.send_message("تم إرسال التقرير اليدوي.", ephemeral=True)
        return

    desc = ""
    for i, (uid, sec) in enumerate(rows, start=1):
        member = interaction.guild.get_member(uid)
        name = member.mention if member else f"`{uid}`"
        desc += f"**{i}.** {name} — {format_seconds(sec)}\n"

    embed = discord.Embed(
        title="التقرير الأسبوعي للدعم الفني",
        description=desc,
        color=discord.Color.gold(),
        timestamp=datetime.now(timezone.utc)
    )
    embed.add_field(name="إجمالي ساعات الأسبوع", value=format_seconds(weekly_total), inline=False)
    embed.add_field(name="عدد الجلسات", value=str(weekly_sessions), inline=False)

    await channel.send(embed=embed)
    await interaction.response.send_message("تم إرسال التقرير اليدوي.", ephemeral=True)

@tree.command(name="ضبط_روم_التقديمات", description="تحديد روم التقديمات الحالي", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(channel="اختر روم التقديمات")
async def set_application_channel_cmd(interaction: discord.Interaction, channel: discord.TextChannel):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    set_config_value(interaction.guild.id, "application_channel_id", channel.id)
    await interaction.response.send_message(f"تم ضبط روم التقديمات: {channel.mention}", ephemeral=True)

@tree.command(name="ضبط_روم_اللوق", description="تحديد روم اللوق الحالي", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(channel="اختر روم اللوق")
async def set_log_channel_cmd(interaction: discord.Interaction, channel: discord.TextChannel):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    set_config_value(interaction.guild.id, "log_channel_id", channel.id)
    await interaction.response.send_message(f"تم ضبط روم اللوق: {channel.mention}", ephemeral=True)

@tree.command(name="ضبط_روم_التقرير_الاسبوعي", description="تحديد روم التقرير الأسبوعي", guild=discord.Object(id=GUILD_ID))
@app_commands.describe(channel="اختر روم التقرير الأسبوعي")
async def set_weekly_channel_cmd(interaction: discord.Interaction, channel: discord.TextChannel):
    if not is_staff(interaction.user):
        await interaction.response.send_message("ما عندك صلاحية.", ephemeral=True)
        return

    set_config_value(interaction.guild.id, "weekly_report_channel_id", channel.id)
    await interaction.response.send_message(f"تم ضبط روم التقرير الأسبوعي: {channel.mention}", ephemeral=True)

# =========================
#        التشغيل
# =========================

@bot.event
async def on_ready():
    init_db()
    ensure_guild_config(GUILD_ID)

    try:
        synced = await tree.sync(guild=discord.Object(id=GUILD_ID))
        print(f"تم تشغيل البوت: {bot.user}")
        print(f"تمت مزامنة {len(synced)} أمر")
    except Exception as e:
        print("خطأ مزامنة:", e)

    if not backup_active_sessions.is_running():
        backup_active_sessions.start()

    if not weekly_report_loop.is_running():
        weekly_report_loop.start()

    bot.add_view(ApplicationPanelView())
    bot.add_view(ReviewApplicationView(applicant_id=0))

bot.run(TOKEN)