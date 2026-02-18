#!/usr/bin/env python3
"""
Telegram Email Extractor Bot - FIXED VERSION
All commands working properly with persistent user memory & subscriptions
"""

import asyncio
import os
import sys
import sqlite3
import zipfile
import re
import time
import secrets
import string
import json
from datetime import datetime, timedelta
from io import BytesIO

try:
    from telethon import TelegramClient, events
    from telethon.tl.types import DocumentAttributeFilename
    from telethon.errors import rpcerrorlist
except ImportError:
    print("❌ ERROR: Telethon not installed. Run: pip install telethon")
    sys.exit(1)

try:
    from pypdf import PdfReader
except ImportError:
    print("❌ ERROR: pypdf not installed. Run: pip install pypdf")
    sys.exit(1)

# ============= CONFIGURATION =============
api_id = 39825037
api_hash = "e1b58b3e463b2df75d363ff4de38ce98"

# ====== ADMIN SETUP ======
ADMIN_USER_ID = 6545531237  # CHANGE THIS TO YOUR ACTUAL USER ID!

# Contact info for users
BOT_ADMIN = "@markBot21"  # Your contact username

# Promo code settings
CODE_LENGTH = 12
CODE_VALID_DAYS = 30
# =========================================

# Setup directories
DOWNLOAD_DIR = "downloads"
DB_FILE = "bot_database_v2.db"
USER_MEMORY_DB = "user_memory.db"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# ============= USER MEMORY DATABASE =============
def init_user_memory_db():
    """Create database for storing user memory - PERSISTENT"""
    try:
        conn = sqlite3.connect(USER_MEMORY_DB)
        c = conn.cursor()
        
        # User conversations and preferences
        c.execute('''CREATE TABLE IF NOT EXISTS user_conversations (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            last_seen TEXT,
            total_messages INTEGER DEFAULT 0,
            last_command TEXT,
            preferences TEXT,
            created_at TEXT,
            updated_at TEXT
        )''')
        
        # Conversation history
        c.execute('''CREATE TABLE IF NOT EXISTS conversation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            message_text TEXT,
            is_bot INTEGER DEFAULT 0,
            timestamp TEXT,
            FOREIGN KEY (user_id) REFERENCES user_conversations (user_id)
        )''')
        
        # User stats
        c.execute('''CREATE TABLE IF NOT EXISTS user_stats (
            user_id INTEGER PRIMARY KEY,
            files_processed INTEGER DEFAULT 0,
            emails_extracted INTEGER DEFAULT 0,
            last_file_date TEXT,
            subscription_days INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES user_conversations (user_id)
        )''')
        
        conn.commit()
        conn.close()
        print(f"✅ User memory database ready: {USER_MEMORY_DB}")
    except Exception as e:
        print(f"❌ Error initializing user memory DB: {e}")
        sys.exit(1)

def update_user_memory(user_id, username=None, message=None, command=None, is_bot=False):
    """Update user memory with new interaction"""
    try:
        conn = sqlite3.connect(USER_MEMORY_DB)
        c = conn.cursor()
        
        now = datetime.now().isoformat()
        
        # Check if user exists
        c.execute('SELECT user_id FROM user_conversations WHERE user_id = ?', (user_id,))
        user_exists = c.fetchone()
        
        if user_exists:
            # Update existing user
            c.execute('''UPDATE user_conversations 
                         SET username = COALESCE(?, username), 
                             last_seen = ?,
                             last_command = COALESCE(?, last_command),
                             total_messages = total_messages + 1,
                             updated_at = ?
                         WHERE user_id = ?''',
                      (username, now, command, now, user_id))
        else:
            # Create new user
            c.execute('''INSERT INTO user_conversations 
                         (user_id, username, last_seen, total_messages, last_command, created_at, updated_at)
                         VALUES (?, ?, ?, 1, ?, ?, ?)''',
                      (user_id, username, now, command, now, now))
            
            # Initialize stats
            try:
                c.execute('''INSERT INTO user_stats (user_id) VALUES (?)''', (user_id,))
            except sqlite3.IntegrityError:
                # Stats already exist
                pass
        
        # Save message to history if provided
        if message is not None:
            c.execute('''INSERT INTO conversation_history 
                         (user_id, message_text, is_bot, timestamp)
                         VALUES (?, ?, ?, ?)''',
                      (user_id, message[:500], 1 if is_bot else 0, now))
        
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Error updating user memory: {e}")

def get_user_memory(user_id):
    """Get user's memory and conversation history"""
    try:
        conn = sqlite3.connect(USER_MEMORY_DB)
        c = conn.cursor()
        
        # Get user info
        c.execute('''SELECT * FROM user_conversations WHERE user_id = ?''', (user_id,))
        user_data = c.fetchone()
        
        if not user_data:
            conn.close()
            return None
        
        # Get conversation history (last 10 messages)
        c.execute('''SELECT message_text, is_bot, timestamp 
                     FROM conversation_history 
                     WHERE user_id = ? 
                     ORDER BY timestamp DESC LIMIT 10''', (user_id,))
        history = c.fetchall()
        
        # Get user stats
        c.execute('''SELECT files_processed, emails_extracted, last_file_date, subscription_days 
                     FROM user_stats WHERE user_id = ?''', (user_id,))
        stats = c.fetchone()
        
        conn.close()
        
        # Parse data
        user_info = {
            'user_id': user_data[0],
            'username': user_data[1],
            'last_seen': user_data[2],
            'total_messages': user_data[3],
            'last_command': user_data[4],
            'preferences': json.loads(user_data[5]) if user_data[5] else {},
            'created_at': user_data[6],
            'updated_at': user_data[7],
            'conversation_history': [
                {
                    'text': msg[0],
                    'is_bot': bool(msg[1]),
                    'time': msg[2]
                }
                for msg in history
            ],
            'stats': {
                'files_processed': stats[0] if stats else 0,
                'emails_extracted': stats[1] if stats else 0,
                'last_file_date': stats[2] if stats else None,
                'subscription_days': stats[3] if stats else 0
            } if stats else {}
        }
        
        return user_info
    except Exception as e:
        print(f"Error getting user memory: {e}")
        return None

def update_user_preferences(user_id, preferences):
    """Update user preferences"""
    try:
        conn = sqlite3.connect(USER_MEMORY_DB)
        c = conn.cursor()
        
        # Get current preferences
        c.execute('SELECT preferences FROM user_conversations WHERE user_id = ?', (user_id,))
        current = c.fetchone()
        
        if current and current[0]:
            current_prefs = json.loads(current[0])
        else:
            current_prefs = {}
        
        # Update with new preferences
        current_prefs.update(preferences)
        
        # Save back
        c.execute('''UPDATE user_conversations 
                     SET preferences = ?, updated_at = ?
                     WHERE user_id = ?''',
                  (json.dumps(current_prefs), datetime.now().isoformat(), user_id))
        
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Error updating preferences: {e}")

def increment_user_stats(user_id, files_processed=0, emails_extracted=0):
    """Increment user statistics"""
    try:
        conn = sqlite3.connect(USER_MEMORY_DB)
        c = conn.cursor()
        
        now = datetime.now().isoformat()
        
        # First check if user stats exist
        c.execute('SELECT user_id FROM user_stats WHERE user_id = ?', (user_id,))
        if not c.fetchone():
            c.execute('INSERT INTO user_stats (user_id) VALUES (?)', (user_id,))
        
        c.execute('''UPDATE user_stats 
                     SET files_processed = files_processed + ?,
                         emails_extracted = emails_extracted + ?,
                         last_file_date = ?
                     WHERE user_id = ?''',
                  (files_processed, emails_extracted, now, user_id))
        
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Error incrementing stats: {e}")

def get_all_users():
    """Get all users with their stats"""
    try:
        conn = sqlite3.connect(USER_MEMORY_DB)
        c = conn.cursor()
        
        c.execute('''SELECT 
                        uc.user_id,
                        uc.username,
                        uc.total_messages,
                        uc.last_seen,
                        uc.created_at,
                        COALESCE(us.files_processed, 0),
                        COALESCE(us.emails_extracted, 0)
                     FROM user_conversations uc
                     LEFT JOIN user_stats us ON uc.user_id = us.user_id
                     ORDER BY uc.last_seen DESC''')
        
        users = []
        for row in c.fetchall():
            users.append({
                'user_id': row[0],
                'username': row[1] or f"User_{row[0]}",
                'total_messages': row[2],
                'last_seen': row[3],
                'created_at': row[4],
                'files_processed': row[5],
                'emails_extracted': row[6]
            })
        
        conn.close()
        return users
    except Exception as e:
        print(f"Error getting users: {e}")
        return []

# ============= PERSISTENT DATABASE =============
def init_database():
    """Initialize database WITHOUT dropping existing tables"""
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        # Create codes table if it doesn't exist
        c.execute('''CREATE TABLE IF NOT EXISTS codes (
            code TEXT PRIMARY KEY,
            created_at TEXT,
            expires_at TEXT,
            used_by INTEGER DEFAULT NULL,
            used_at TEXT DEFAULT NULL
        )''')
        
        # Create users table if it doesn't exist
        c.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            code_used TEXT,
            subscribed_until TEXT,
            created_at TEXT
        )''')
        
        conn.commit()
        
        # Show existing users count
        c.execute("SELECT COUNT(*) FROM users")
        user_count = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM codes")
        code_count = c.fetchone()[0]
        
        conn.close()
        
        print(f"✅ Database loaded: {DB_FILE}")
        print(f"   📊 Existing users: {user_count}")
        print(f"   🔑 Existing codes: {code_count}")
        
    except Exception as e:
        print(f"❌ Error initializing database: {e}")
        sys.exit(1)

def add_code_to_db(code):
    """Add a new promo code to database"""
    try:
        created_at = datetime.now()
        expires_at = created_at + timedelta(days=CODE_VALID_DAYS)
        
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        c.execute('''INSERT INTO codes (code, created_at, expires_at) 
                     VALUES (?, ?, ?)''',
                  (code, created_at.isoformat(), expires_at.isoformat()))
        conn.commit()
        conn.close()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        print(f"Error adding code: {e}")
        return False

def use_code(code, user_id, username):
    """Use a promo code for a user"""
    conn = None
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        # Check if code exists and is not used
        c.execute('''SELECT expires_at, used_by FROM codes 
                     WHERE code = ?''', (code,))
        result = c.fetchone()
        
        if not result:
            return {"success": False, "message": "❌ Invalid code. Contact @markBot21"}
        
        expires_at_str, used_by = result
        expires_at = datetime.fromisoformat(expires_at_str)
        
        # Check if expired
        if expires_at < datetime.now():
            return {"success": False, "message": "❌ Code expired. Contact @markBot21"}
        
        # Check if already used
        if used_by is not None:
            return {"success": False, "message": "❌ Code already used. Contact @markBot21"}
        
        # Check if user already has subscription
        c.execute('''SELECT subscribed_until FROM users 
                     WHERE user_id = ?''', (user_id,))
        user_result = c.fetchone()
        
        if user_result:
            subscribed_until_str = user_result[0]
            if subscribed_until_str:
                subscribed_until = datetime.fromisoformat(subscribed_until_str)
                if subscribed_until > datetime.now():
                    return {"success": False, "message": "✅ You already have an active subscription!"}
        
        # Mark code as used
        c.execute('''UPDATE codes SET used_by = ?, used_at = ? 
                     WHERE code = ?''',
                  (user_id, datetime.now().isoformat(), code))
        
        # Add/update user with subscription
        subscribed_until = expires_at
        
        c.execute('''INSERT OR REPLACE INTO users 
                     (user_id, username, code_used, subscribed_until, created_at)
                     VALUES (?, ?, ?, ?, ?)''',
                  (user_id, username, code, subscribed_until.isoformat(), 
                   datetime.now().isoformat()))
        
        conn.commit()
        
        # Update user memory with subscription days
        days_valid = (expires_at - datetime.now()).days
        update_user_preferences(user_id, {'subscription_days': days_valid})
        
        return {
            "success": True,
            "message": f"✅ **Subscription Activated!**\n\n"
                      f"**Valid until:** {subscribed_until.strftime('%B %d, %Y %H:%M')}\n"
                      f"**Days valid:** {days_valid} days\n\n"
                      f"You can now send ZIP files with PDFs!\n\n"
                      f"**Need help?** Contact {BOT_ADMIN}"
        }
        
    except Exception as e:
        if conn:
            conn.rollback()
        return {"success": False, "message": f"❌ Error: {str(e)[:100]}"}
    finally:
        if conn:
            conn.close()

def check_subscription(user_id):
    """Check if user has active subscription"""
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        c.execute('''SELECT subscribed_until FROM users 
                     WHERE user_id = ?''', (user_id,))
        
        result = c.fetchone()
        conn.close()
        
        if result and result[0]:
            subscribed_until_str = result[0]
            subscribed_until = datetime.fromisoformat(subscribed_until_str)
            if subscribed_until > datetime.now():
                days_left = (subscribed_until - datetime.now()).days
                return {
                    "active": True,
                    "expires": subscribed_until,
                    "days_left": days_left
                }
        
        return {"active": False}
    except Exception as e:
        print(f"Error checking subscription: {e}")
        return {"active": False}

def get_all_codes():
    """Get all promo codes"""
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        c.execute('''SELECT code, created_at, expires_at, used_by, used_at 
                     FROM codes ORDER BY created_at DESC''')
        
        codes = []
        for row in c.fetchall():
            codes.append({
                "code": row[0],
                "created": datetime.fromisoformat(row[1]) if row[1] else None,
                "expires": datetime.fromisoformat(row[2]) if row[2] else None,
                "used_by": row[3],
                "used_at": datetime.fromisoformat(row[4]) if row[4] else None
            })
        
        conn.close()
        return codes
    except Exception as e:
        print(f"Error getting codes: {e}")
        return []

# ============= EMAIL EXTRACTION =============
def extract_emails_from_pdf(pdf_bytes):
    """Extract emails from PDF"""
    emails = set()
    
    try:
        pdf_stream = BytesIO(pdf_bytes)
        reader = PdfReader(pdf_stream)
        
        # Extract text from all pages
        all_text = ""
        for page in reader.pages:
            try:
                text = page.extract_text()
                if text:
                    all_text += text + " "
            except:
                continue
        
        # Email regex pattern
        email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
        found = re.findall(email_pattern, all_text)
        
        for email in found:
            email = email.lower().strip()
            # Basic validation
            if '@' in email and '.' in email.split('@')[1]:
                emails.add(email)
        
    except Exception as e:
        print(f"PDF error: {e}")
    
    return emails

async def extract_from_zip(event, zip_path, filename, user_id):
    """Extract emails from PDFs in ZIP and update user stats"""
    try:
        with zipfile.ZipFile(zip_path, 'r') as z:
            # Find PDFs
            pdf_files = [f for f in z.namelist() if f.lower().endswith('.pdf')]
            
            if not pdf_files:
                await event.reply("❌ No PDF files found in ZIP.")
                return
            
            await event.reply(f"📊 Found {len(pdf_files)} PDF(s). Processing...")
            
            all_emails = set()
            
            for i, pdf_name in enumerate(pdf_files, 1):
                try:
                    # Progress update
                    if i % 3 == 0:
                        await event.reply(f"📄 Processing {i}/{len(pdf_files)}...")
                    
                    # Read and extract
                    pdf_data = z.read(pdf_name)
                    emails = extract_emails_from_pdf(pdf_data)
                    
                    if emails:
                        all_emails.update(emails)
                        
                except Exception as e:
                    print(f"Error with {pdf_name}: {e}")
                    continue
            
            # Show results
            if all_emails:
                # Create results file
                result_text = f"📧 EMAILS EXTRACTED: {len(all_emails)}\n"
                result_text += f"File: {filename}\n"
                result_text += f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                result_text += "="*50 + "\n\n"
                
                for idx, email in enumerate(sorted(all_emails), 1):
                    result_text += f"{idx}. {email}\n"
                
                # Save to file
                result_file = f"emails_{int(time.time())}.txt"
                result_path = os.path.join(DOWNLOAD_DIR, result_file)
                
                with open(result_path, 'w', encoding='utf-8') as f:
                    f.write(result_text)
                
                # Update user stats
                increment_user_stats(user_id, files_processed=1, emails_extracted=len(all_emails))
                
                # Send results
                await event.reply(
                    f"✅ **Extraction Complete!**\n"
                    f"Found {len(all_emails)} unique emails.\n"
                    f"Sending results file..."
                )
                
                await event.reply(
                    file=result_path,
                    message=f"📧 {len(all_emails)} emails extracted"
                )
                
                # Cleanup
                try:
                    os.remove(result_path)
                except:
                    pass
                
            else:
                await event.reply(
                    f"❌ No emails found in {len(pdf_files)} PDF(s).\n"
                    f"Make sure PDFs contain selectable text (not scanned images)."
                )
                
    except zipfile.BadZipFile:
        await event.reply("❌ Invalid ZIP file.")
    except Exception as e:
        await event.reply(f"❌ Error: {str(e)[:200]}")

# ============= BOT =============
async def run_bot():
    """Main bot function"""
    client = TelegramClient("session", api_id, api_hash)
    
    @client.on(events.NewMessage(pattern='/start'))
    async def start_handler(event):
        """Start command"""
        user_id = event.sender_id
        username = event.sender.username or "User"
        
        # Update user memory
        update_user_memory(user_id, username, event.raw_text, '/start')
        
        # Admin welcome
        if user_id == ADMIN_USER_ID:
            memory = get_user_memory(user_id)
            memory_msg = ""
            if memory:
                memory_msg = f"\n📊 **Your stats:**\n"
                memory_msg += f"• Messages: {memory['total_messages']}\n"
                memory_msg += f"• Last seen: {memory['last_seen'][:19] if memory['last_seen'] else 'Never'}\n"
                memory_msg += f"• Active since: {memory['created_at'][:19] if memory['created_at'] else 'Unknown'}"
            
            await event.reply(
                f"👑 **Welcome Admin!**{memory_msg}\n\n"
                f"Your ID: `{user_id}`\n"
                f"Contact for users: {BOT_ADMIN}\n\n"
                f"**Commands:**\n"
                f"• `/gen` - Generate {CODE_VALID_DAYS}-day code\n"
                f"• `/create CODE DAYS` - Create custom code\n"
                f"• `/update CODE DAYS` - Update code duration\n"
                f"• `/list` - List all codes\n"
                f"• `/users` - Show users\n"
                f"• `/memory USER_ID` - Check user memory\n"
                f"• `/test` - Test extraction\n\n"
                f"**NOTE:** User subscriptions now persist after bot reset!"
            )
            return
        
        # Check subscription
        sub = check_subscription(user_id)
        
        if sub["active"]:
            # Get user memory
            memory = get_user_memory(user_id)
            memory_msg = ""
            if memory and memory['stats']['files_processed'] > 0:
                memory_msg = f"\n📊 **Your stats:**\n"
                memory_msg += f"• Files processed: {memory['stats']['files_processed']}\n"
                memory_msg += f"• Emails extracted: {memory['stats']['emails_extracted']}\n"
                if memory['stats']['last_file_date']:
                    memory_msg += f"• Last file: {memory['stats']['last_file_date'][:19]}"
            
            await event.reply(
                f"🤖 **Welcome back {username}!**{memory_msg}\n\n"
                f"✅ **Active Subscription**\n"
                f"📅 Expires: {sub['expires'].strftime('%B %d, %Y %H:%M')}\n"
                f"⏳ Days left: {sub['days_left']}\n\n"
                f"Send me a ZIP file with PDFs to extract emails!\n\n"
                f"**Need renewal?** Contact {BOT_ADMIN}"
            )
        else:
            await event.reply(
                f"🤖 **Email Extractor Bot**\n\n"
                f"I extract emails from PDFs in ZIP files.\n\n"
                f"**🔒 Requires access code**\n\n"
                f"**To get a code:**\n"
                f"👉 Contact {BOT_ADMIN} 👈\n\n"
                f"**Already have a code?**\n"
                f"Send: `/use YOUR_CODE`\n\n"
                f"**Need help?** Send `/help`\n"
                f"**See your history?** Send `/myinfo`"
            )
    
    @client.on(events.NewMessage(pattern='/help'))
    async def help_handler(event):
        """Help command"""
        user_id = event.sender_id
        update_user_memory(user_id, command='/help')
        
        await event.reply(
            f"📖 **How to use:**\n\n"
            f"1. **Get code** from {BOT_ADMIN}\n"
            f"2. **Activate:** `/use YOUR_CODE`\n"
            f"3. **Send ZIP** with PDFs\n"
            f"4. **Get emails** as text file\n\n"
            f"**Commands:**\n"
            f"• `/use CODE` - Activate code\n"
            f"• `/status` - Check subscription\n"
            f"• `/myinfo` - See your usage stats\n"
            f"• `/contact` - Contact info\n\n"
            f"**Need help?** Contact {BOT_ADMIN}"
        )
    
    @client.on(events.NewMessage(pattern='/use'))
    async def use_handler(event):
        """Use a promo code"""
        user_id = event.sender_id
        username = event.sender.username or "User"
        
        # Update user memory
        update_user_memory(user_id, username, event.raw_text, '/use')
        
        # Get code from message
        parts = event.raw_text.split()
        if len(parts) < 2:
            await event.reply(
                f"**Usage:** `/use YOUR_CODE`\n\n"
                f"**Example:** `/use ABC123DEF456`\n\n"
                f"**Don't have a code?**\n"
                f"Contact {BOT_ADMIN}"
            )
            return
        
        code = parts[1].upper().strip()
        await event.reply(f"🔑 Processing code: `{code}`...")
        
        # Use the code
        result = use_code(code, user_id, username)
        await event.reply(result["message"])
    
    @client.on(events.NewMessage(pattern='/status'))
    async def status_handler(event):
        """Check subscription status"""
        user_id = event.sender_id
        update_user_memory(user_id, command='/status')
        
        # Admin check
        if user_id == ADMIN_USER_ID:
            codes = get_all_codes()
            users = get_all_users()
            
            active_users = 0
            for u in users:
                try:
                    last_seen = datetime.fromisoformat(u['last_seen'])
                    if last_seen > datetime.now() - timedelta(days=7):
                        active_users += 1
                except:
                    pass
            
            await event.reply(
                f"👑 **Admin Status**\n\n"
                f"**Total codes:** {len(codes)}\n"
                f"**Used codes:** {sum(1 for c in codes if c['used_by'])}\n"
                f"**Available codes:** {sum(1 for c in codes if not c['used_by'])}\n"
                f"**Total users:** {len(users)}\n"
                f"**Active users (last 7 days):** {active_users}\n\n"
                f"**Commands:**\n"
                f"• `/gen` - Standard {CODE_VALID_DAYS}-day code\n"
                f"• `/create CODE DAYS` - Custom code\n"
                f"• `/list` - View all codes\n"
                f"• `/users` - View user statistics\n\n"
                f"**NOTE:** Database now persists user subscriptions!"
            )
            return
        
        # User check
        sub = check_subscription(user_id)
        
        if sub["active"]:
            await event.reply(
                f"✅ **Active Subscription**\n\n"
                f"📅 **Expires:** {sub['expires'].strftime('%B %d, %Y %H:%M')}\n"
                f"⏳ **Days left:** {sub['days_left']}\n\n"
                f"Send ZIP files to extract emails!\n\n"
                f"**See your usage stats:** `/myinfo`"
            )
        else:
            await event.reply(
                f"❌ **No Active Subscription**\n\n"
                f"You need an access code.\n\n"
                f"**Get code from:**\n"
                f"👉 {BOT_ADMIN} 👈\n\n"
                f"Then use: `/use YOUR_CODE`"
            )
    
    @client.on(events.NewMessage(pattern='/myinfo'))
    async def myinfo_handler(event):
        """Show user's personal information and stats"""
        user_id = event.sender_id
        update_user_memory(user_id, command='/myinfo')
        
        memory = get_user_memory(user_id)
        
        if not memory:
            await event.reply("❌ No information found. Try sending a message first.")
            return
        
        sub = check_subscription(user_id)
        
        response = f"👤 **Your Information**\n\n"
        response += f"**User ID:** `{user_id}`\n"
        response += f"**Username:** {memory['username'] or 'Not set'}\n"
        response += f"**First seen:** {memory['created_at'][:19] if memory['created_at'] else 'Unknown'}\n"
        response += f"**Last active:** {memory['last_seen'][:19] if memory['last_seen'] else 'Unknown'}\n"
        response += f"**Total messages:** {memory['total_messages']}\n\n"
        
        response += f"📊 **Usage Statistics:**\n"
        response += f"• Files processed: {memory['stats']['files_processed']}\n"
        response += f"• Emails extracted: {memory['stats']['emails_extracted']}\n"
        
        if memory['stats']['last_file_date']:
            try:
                last_file = datetime.fromisoformat(memory['stats']['last_file_date'])
                response += f"• Last file processed: {last_file.strftime('%Y-%m-%d %H:%M')}\n"
            except:
                response += f"• Last file processed: Unknown\n"
        else:
            response += f"• Last file processed: Never\n"
        
        response += f"\n🔐 **Subscription:** "
        if sub["active"]:
            response += f"✅ ACTIVE\n"
            response += f"• Expires: {sub['expires'].strftime('%B %d, %Y %H:%M')}\n"
            response += f"• Days left: {sub['days_left']}\n"
        else:
            response += f"❌ INACTIVE\n"
            response += f"Get code from {BOT_ADMIN}\n"
        
        await event.reply(response)
    
    @client.on(events.NewMessage(pattern='/memory'))
    async def memory_handler(event):
        """Check user memory - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply(f"❌ Admin only.")
            return
        
        # Parse the command
        parts = event.raw_text.split()
        if len(parts) < 2:
            await event.reply(
                f"**Usage:** `/memory USER_ID`\n\n"
                f"**Example:** `/memory 123456789`\n\n"
                f"**To see all users:** `/users`"
            )
            return
        
        try:
            target_user_id = int(parts[1])
        except ValueError:
            await event.reply("❌ USER_ID must be a number")
            return
        
        memory = get_user_memory(target_user_id)
        
        if not memory:
            await event.reply(f"❌ No memory found for user {target_user_id}")
            return
        
        response = f"🧠 **User Memory - ID: {target_user_id}**\n\n"
        response += f"**Username:** {memory['username'] or 'Not set'}\n"
        response += f"**Created:** {memory['created_at'][:19] if memory['created_at'] else 'Unknown'}\n"
        response += f"**Last seen:** {memory['last_seen'][:19] if memory['last_seen'] else 'Unknown'}\n"
        response += f"**Total messages:** {memory['total_messages']}\n"
        response += f"**Last command:** {memory['last_command'] or 'None'}\n\n"
        
        response += f"📊 **Statistics:**\n"
        response += f"• Files processed: {memory['stats']['files_processed']}\n"
        response += f"• Emails extracted: {memory['stats']['emails_extracted']}\n"
        response += f"• Subscription days: {memory['stats']['subscription_days']}\n"
        
        if memory['stats']['last_file_date']:
            try:
                last_file = datetime.fromisoformat(memory['stats']['last_file_date'])
                response += f"• Last file: {last_file.strftime('%Y-%m-%d %H:%M')}\n"
            except:
                response += f"• Last file: Unknown\n"
        
        # Check subscription
        sub = check_subscription(target_user_id)
        response += f"\n🔐 **Subscription:** "
        if sub["active"]:
            response += f"✅ ACTIVE\n"
            response += f"• Expires: {sub['expires'].strftime('%B %d, %Y %H:%M')}\n"
            response += f"• Days left: {sub['days_left']}\n"
        else:
            response += f"❌ INACTIVE\n"
        
        await event.reply(response[:4000])
    
    @client.on(events.NewMessage(pattern='/users'))
    async def users_handler(event):
        """List all users - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply(f"❌ Admin only.")
            return
        
        update_user_memory(user_id, command='/users')
        
        users = get_all_users()
        
        if not users:
            await event.reply("📋 No users found yet.")
            return
        
        response = f"👥 **All Users ({len(users)})**\n\n"
        
        for user in users:
            try:
                last_seen = datetime.fromisoformat(user['last_seen'])
                days_ago = (datetime.now() - last_seen).days
                
                activity = "🟢" if days_ago == 0 else "🟡" if days_ago <= 7 else "🔴"
                
                response += f"{activity} **{user['username']}**\n"
                response += f"ID: `{user['user_id']}` | Messages: {user['total_messages']}\n"
                response += f"Files: {user['files_processed']} | Emails: {user['emails_extracted']}\n"
                response += f"Last seen: {days_ago} day(s) ago\n"
                response += "─" * 30 + "\n"
                
                if len(response) > 3500:
                    response += "... (truncated)"
                    break
            except:
                continue
        
        response += f"\n**Activity Key:**\n"
        response += f"🟢 Active today | 🟡 Active last week | 🔴 Inactive\n"
        response += f"\n**For detailed info:** `/memory USER_ID`"
        
        await event.reply(response)
    
    @client.on(events.NewMessage(pattern='/gen'))
    async def gen_handler(event):
        """Generate new promo code - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply(f"❌ Admin only. Contact {BOT_ADMIN} for codes.")
            return
        
        update_user_memory(user_id, command='/gen')
        
        # Generate unique code
        alphabet = string.ascii_uppercase + string.digits
        max_attempts = 10
        code = None
        
        for _ in range(max_attempts):
            candidate = ''.join(secrets.choice(alphabet) for _ in range(CODE_LENGTH))
            if add_code_to_db(candidate):
                code = candidate
                break
        
        if not code:
            await event.reply("❌ Failed to generate unique code. Try again.")
            return
        
        expires = datetime.now() + timedelta(days=CODE_VALID_DAYS)
        
        await event.reply(
            f"✅ **NEW CODE GENERATED**\n\n"
            f"**Code:** `{code}`\n"
            f"**Expires:** {expires.strftime('%B %d, %Y %H:%M')}\n"
            f"**Valid for:** {CODE_VALID_DAYS} days\n\n"
            f"**Give this to users:**\n"
            f"Tell them to send: `/use {code}`\n\n"
            f"**Your contact:** {BOT_ADMIN}"
        )
    
    @client.on(events.NewMessage(pattern='/create'))
    async def create_handler(event):
        """Create a custom code with specific days - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply(f"❌ Admin only. Contact {BOT_ADMIN} for codes.")
            return
        
        update_user_memory(user_id, command='/create')
        
        # Parse the command
        parts = event.raw_text.split()
        if len(parts) < 3:
            await event.reply(
                f"**Usage:** `/create CODE DAYS`\n\n"
                f"**Example:** `/create MYCODE123 20`\n\n"
                f"**Note:**\n"
                f"• CODE can be any text (auto-uppercased)\n"
                f"• DAYS is the number of days code should work\n"
                f"• Code will work for ONE user only\n"
                f"• Maximum 365 days"
            )
            return
        
        code = parts[1].upper().strip()
        
        try:
            days = int(parts[2])
            if days <= 0:
                await event.reply("❌ Days must be greater than 0")
                return
            if days > 365:
                await event.reply("❌ Maximum 365 days allowed")
                return
        except ValueError:
            await event.reply("❌ Days must be a number (e.g., 20)")
            return
        
        # Add custom code to database
        created_at = datetime.now()
        expires_at = created_at + timedelta(days=days)
        
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        try:
            c.execute('''INSERT INTO codes (code, created_at, expires_at) 
                         VALUES (?, ?, ?)''',
                      (code, created_at.isoformat(), expires_at.isoformat()))
            conn.commit()
            
            await event.reply(
                f"✅ **CUSTOM CODE CREATED**\n\n"
                f"**Code:** `{code}`\n"
                f"**Valid for:** {days} days\n"
                f"**Expires:** {expires_at.strftime('%B %d, %Y %H:%M')}\n"
                f"**Works for:** ONE user only\n\n"
                f"**Give this to user:**\n"
                f"Tell them to send: `/use {code}`\n\n"
                f"**Your contact:** {BOT_ADMIN}"
            )
            
        except sqlite3.IntegrityError:
            await event.reply(f"❌ Code `{code}` already exists. Choose a different code.")
        except Exception as e:
            await event.reply(f"❌ Error creating code: {str(e)[:100]}")
        finally:
            conn.close()
    
    @client.on(events.NewMessage(pattern='/update'))
    async def update_handler(event):
        """Update an existing code's days - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply(f"❌ Admin only.")
            return
        
        update_user_memory(user_id, command='/update')
        
        # Parse the command
        parts = event.raw_text.split()
        if len(parts) < 3:
            await event.reply(
                f"**Usage:** `/update CODE NEW_DAYS`\n\n"
                f"**Example:** `/update MYCODE123 30`\n\n"
                f"**Note:**\n"
                f"• Updates expiration date\n"
                f"• Works for unused codes only\n"
                f"• Maximum 365 days\n\n"
                f"**Check codes:** Use `/list` to see all codes"
            )
            return
        
        code = parts[1].upper().strip()
        
        try:
            new_days = int(parts[2])
            if new_days <= 0:
                await event.reply("❌ Days must be greater than 0")
                return
            if new_days > 365:
                await event.reply("❌ Maximum 365 days allowed")
                return
        except ValueError:
            await event.reply("❌ Days must be a number (e.g., 30)")
            return
        
        # Update code in database
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        try:
            # Check if code exists and is not used
            c.execute('''SELECT used_by FROM codes WHERE code = ?''', (code,))
            result = c.fetchone()
            
            if not result:
                await event.reply(f"❌ Code `{code}` not found.")
                return
            
            used_by = result[0]
            if used_by is not None:
                await event.reply(f"❌ Code `{code}` already used by user {used_by}. Cannot update.")
                return
            
            # Update expiration
            new_expires = datetime.now() + timedelta(days=new_days)
            c.execute('''UPDATE codes SET expires_at = ? WHERE code = ?''',
                      (new_expires.isoformat(), code))
            conn.commit()
            
            await event.reply(
                f"✅ **CODE UPDATED**\n\n"
                f"**Code:** `{code}`\n"
                f"**New duration:** {new_days} days\n"
                f"**New expires:** {new_expires.strftime('%B %d, %Y %H:%M')}\n"
                f"**Status:** Available for use\n\n"
                f"User can now use: `/use {code}`"
            )
            
        except Exception as e:
            conn.rollback()
            await event.reply(f"❌ Error updating code: {str(e)[:100]}")
        finally:
            conn.close()
    
    @client.on(events.NewMessage(pattern='/list'))
    async def list_handler(event):
        """List all codes - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply("❌ Admin only.")
            return
        
        update_user_memory(user_id, command='/list')
        
        codes = get_all_codes()
        
        if not codes:
            await event.reply("📋 No codes generated yet. Use `/gen`")
            return
        
        response = "📋 **ALL CODES**\n\n"
        
        for code_info in codes:
            status = "✅ AVAILABLE" if not code_info["used_by"] else "❌ USED"
            response += f"**{code_info['code']}** - {status}\n"
            
            if code_info['expires']:
                response += f"Expires: {code_info['expires'].strftime('%Y-%m-%d %H:%M')}\n"
            
            if code_info["used_by"]:
                response += f"Used by: User {code_info['used_by']}\n"
            
            response += "---\n"
            
            if len(response) > 3500:
                response += "... (truncated)"
                break
        
        await event.reply(response)
    
    @client.on(events.NewMessage(pattern='/contact'))
    async def contact_handler(event):
        """Contact info"""
        user_id = event.sender_id
        update_user_memory(user_id, command='/contact')
        
        await event.reply(
            f"📞 **Contact Information**\n\n"
            f"**For access codes:**\n"
            f"👉 **{BOT_ADMIN}** 👈\n\n"
            f"**Response time:** Within 24 hours\n\n"
            f"Only {BOT_ADMIN} can provide codes."
        )
    
    @client.on(events.NewMessage(pattern='/test'))
    async def test_handler(event):
        """Test email extraction - ADMIN ONLY"""
        user_id = event.sender_id
        
        if user_id != ADMIN_USER_ID:
            await event.reply("❌ Admin only.")
            return
        
        update_user_memory(user_id, command='/test')
        
        if event.document:
            name = "file.zip"
            for attr in event.document.attributes:
                if isinstance(attr, DocumentAttributeFilename):
                    name = attr.file_name
            
            if name.lower().endswith('.zip'):
                await event.reply("👑 **Admin test mode** - Processing...")
                
                # Download and process
                zip_path = os.path.join(DOWNLOAD_DIR, f"test_{int(time.time())}.zip")
                await event.download_media(file=zip_path)
                await extract_from_zip(event, zip_path, name, user_id)
                
                if os.path.exists(zip_path):
                    os.remove(zip_path)
                return
        
        await event.reply("👑 **Admin:** Send a ZIP file to test extraction.")
    
    @client.on(events.NewMessage)
    async def main_handler(event):
        """Main message handler"""
        # Ignore empty messages
        if not event.message:
            return
            
        user_id = event.sender_id
        username = event.sender.username or "User"
        message_text = event.raw_text or ""
        
        # Update user memory for all messages (but not for commands to avoid duplication)
        if not message_text.startswith('/'):
            update_user_memory(user_id, username, message_text)
        
        # Ignore commands (already handled)
        if message_text.startswith('/'):
            return
        
        # For admin, allow testing
        if user_id == ADMIN_USER_ID:
            if event.document:
                name = "file.zip"
                for attr in event.document.attributes:
                    if isinstance(attr, DocumentAttributeFilename):
                        name = attr.file_name
                
                if name.lower().endswith('.zip'):
                    await event.reply("👑 **Admin processing...**")
                    zip_path = os.path.join(DOWNLOAD_DIR, f"{int(time.time())}.zip")
                    await event.download_media(file=zip_path)
                    await extract_from_zip(event, zip_path, name, user_id)
                    
                    if os.path.exists(zip_path):
                        os.remove(zip_path)
                    return
            
            # Get admin memory
            memory = get_user_memory(user_id)
            memory_msg = ""
            if memory and memory['total_messages'] > 0:
                memory_msg = f"\n\n📊 **Your stats:**\n"
                memory_msg += f"• Total messages: {memory['total_messages']}\n"
                memory_msg += f"• Last command: {memory['last_command'] or 'None'}"
            
            await event.reply(
                f"👑 **Admin Commands:**{memory_msg}\n\n"
                f"• `/gen` - Generate {CODE_VALID_DAYS}-day code\n"
                f"• `/create CODE DAYS` - Create custom code\n"
                f"• `/update CODE DAYS` - Update code duration\n"
                f"• `/list` - List codes\n"
                f"• `/users` - Show user statistics\n"
                f"• `/memory USER_ID` - Check user memory\n"
                f"• `/test` - Test extraction\n"
                f"• Send ZIP - Test extraction\n\n"
                f"**Contact for users:** {BOT_ADMIN}"
            )
            return
        
        # Check user subscription
        sub = check_subscription(user_id)
        
        if not sub["active"]:
            await event.reply(
                f"🔒 **Access Required**\n\n"
                f"You need an active subscription.\n\n"
                f"**To get access:**\n"
                f"1. Contact {BOT_ADMIN}\n"
                f"2. Get your access code\n"
                f"3. Send: `/use YOUR_CODE`\n\n"
                f"**Need help?** Send `/help`\n"
                f"**See your info?** Send `/myinfo`"
            )
            return
        
        # Process ZIP files for subscribed users
        if event.document:
            name = "file.zip"
            for attr in event.document.attributes:
                if isinstance(attr, DocumentAttributeFilename):
                    name = attr.file_name
            
            if name.lower().endswith('.zip'):
                await event.reply(f"📥 Processing your file...")
                zip_path = os.path.join(DOWNLOAD_DIR, f"{int(time.time())}.zip")
                await event.download_media(file=zip_path)
                await extract_from_zip(event, zip_path, name, user_id)
                
                if os.path.exists(zip_path):
                    os.remove(zip_path)
                return
        
        # Get user memory
        memory = get_user_memory(user_id)
        memory_msg = ""
        if memory and memory['stats']['files_processed'] > 0:
            memory_msg = f"\n\n📊 **Your stats:**\n"
            memory_msg += f"• Files processed: {memory['stats']['files_processed']}\n"
            memory_msg += f"• Emails extracted: {memory['stats']['emails_extracted']}\n"
            if memory['stats']['last_file_date']:
                try:
                    last_file = datetime.fromisoformat(memory['stats']['last_file_date'])
                    memory_msg += f"• Last file: {last_file.strftime('%Y-%m-%d %H:%M')}"
                except:
                    pass
        
        await event.reply(
            f"Send me a **ZIP file** with PDFs to extract emails.{memory_msg}\n\n"
            f"**Your subscription:**\n"
            f"• Active until: {sub['expires'].strftime('%B %d, %Y %H:%M')}\n"
            f"• Days left: {sub['days_left']}\n\n"
            f"**Need renewal?** Contact {BOT_ADMIN}\n"
            f"**See your info?** Send `/myinfo`"
        )
    
    # Start bot
    try:
        await client.start()
    except Exception as e:
        print(f"❌ Failed to start client: {e}")
        return
    
    me = await client.get_me()
    print("="*60)
    print("🤖 EMAIL EXTRACTOR BOT - FIXED VERSION")
    print("="*60)
    print(f"Bot: @{me.username}")
    print(f"Admin contact: {BOT_ADMIN}")
    print(f"Admin User ID: {ADMIN_USER_ID}")
    print(f"Database: {DB_FILE}")
    print(f"User Memory DB: {USER_MEMORY_DB}")
    print("\n" + "="*60)
    print("✅ BOT IS RUNNING!")
    print("\n**IMPORTANT FEATURE:**")
    print("✅ User subscriptions now persist after bot reset!")
    print("✅ All commands are working properly!")
    print("\n**For users to get codes:**")
    print(f"Tell them to contact {BOT_ADMIN}")
    print("\n**New Commands for Users:**")
    print("/myinfo - See personal usage stats and history")
    print("\n**Admin Commands:**")
    print("/gen - Generate standard code")
    print("/create CODE DAYS - Create custom code")
    print("/update CODE DAYS - Update code duration")
    print("/list - List all codes")
    print("/users - View all users")
    print("/memory USER_ID - Check user memory")
    print("/test - Test extraction")
    print("="*60)
    
    try:
        await client.run_until_disconnected()
    except KeyboardInterrupt:
        print("\n🛑 Bot stopped by user")
    except Exception as e:
        print(f"❌ Error during execution: {e}")

def main():
    """Main function"""
    print("🚀 Starting Email Extractor Bot with PERSISTENT User Memory...")
    print(f"📞 Contact for codes: {BOT_ADMIN}")
    
    # Check if admin ID is still default
    if ADMIN_USER_ID == 6545531237:
        print("\n⚠️ **IMPORTANT:** You need to set your actual Telegram User ID!")
        print("1. Send /myid to @userinfobot on Telegram")
        print("2. Get your User ID (it's a number)")
        print("3. Edit line 37: ADMIN_USER_ID = YOUR_ACTUAL_ID")
        print("4. Save and restart the bot")
        print("\nFor now, I'll continue with the default ID...")
        print("But some admin commands may not work for you!\n")
    
    # Initialize databases
    init_database()
    init_user_memory_db()
    
    # Run bot
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    try:
        loop.run_until_complete(run_bot())
    except KeyboardInterrupt:
        print("\n🛑 Bot stopped by user")
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        loop.close()
        print("👋 Bot shut down")
        print("📊 Note: All user data and subscriptions are saved for next restart!")

if __name__ == "__main__":
    main()