import os
import asyncio
import yt_dlp
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

BOT_TOKEN = os.getenv("BOT_TOKEN")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

class DownloadStates(StatesGroup):
    waiting_for_url = State()
    waiting_for_quality = State()

user_urls = {}

def detect_platform(url: str) -> str:
    if "instagram.com" in url or "instagr.am" in url:
        return "Instagram"
    elif "tiktok.com" in url:
        return "TikTok"
    elif "youtube.com" in url or "youtu.be" in url:
        return "YouTube"
    return "Unknown"

def get_available_formats(url: str) -> list:
    ydl_opts = {"quiet": True, "no_warnings": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            formats = info.get("formats", [])
            seen = set()
            qualities = []
            for f in reversed(formats):
                height = f.get("height")
                if height and f.get("vcodec") != "none":
                    label = f"{height}p"
                    if label not in seen:
                        seen.add(label)
                        qualities.append((label, f["format_id"]))
            if not qualities:
                qualities = [("Лучшее качество", "bestvideo+bestaudio/best")]
            return qualities[:5]
    except Exception:
        return [("Лучшее качество", "bestvideo+bestaudio/best")]

async def download_video(url: str, format_id: str) -> str:
    output_path = f"/tmp/video_{asyncio.get_event_loop().time():.0f}.%(ext)s"
    if format_id == "bestvideo+bestaudio/best":
        fmt = "bestvideo+bestaudio/best"
    else:
        fmt = f"{format_id}+bestaudio/best"

    ydl_opts = {
        "format": fmt,
        "outtmpl": output_path,
        "quiet": True,
        "no_warnings": True,
        "merge_output_format": "mp4",
        "postprocessors": [{
            "key": "FFmpegVideoConvertor",
            "preferedformat": "mp4",
        }],
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if not filename.endswith(".mp4"):
                filename = filename.rsplit(".", 1)[0] + ".mp4"
            return filename
    except Exception as e:
        raise Exception(f"Ошибка скачивания: {e}")

@dp.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 Привет! Я бот для скачивания видео.\n\n"
        "📥 Поддерживаю:\n"
        "• YouTube\n"
        "• TikTok\n"
        "• Instagram\n\n"
        "Просто отправь мне ссылку на видео 👇"
    )
    await state.set_state(DownloadStates.waiting_for_url)

@dp.message(DownloadStates.waiting_for_url)
async def handle_url(message: types.Message, state: FSMContext):
    url = message.text.strip()
    platform = detect_platform(url)

    if platform == "Unknown":
        await message.answer("❌ Неподдерживаемая ссылка. Отправь ссылку на YouTube, TikTok или Instagram.")
        return

    msg = await message.answer(f"🔍 Определяю доступные форматы для {platform}...")

    try:
        qualities = await asyncio.get_event_loop().run_in_executor(
            None, get_available_formats, url
        )
    except Exception:
        await msg.edit_text("❌ Не удалось получить информацию о видео. Проверь ссылку.")
        return

    user_urls[message.from_user.id] = url

    buttons = []
    for label, fmt_id in qualities:
        buttons.append([InlineKeyboardButton(
            text=f"📹 {label}",
            callback_data=f"quality:{fmt_id}"
        )])

    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
    await msg.edit_text(
        f"✅ Видео найдено ({platform})\n\nВыбери качество:",
        reply_markup=keyboard
    )
    await state.set_state(DownloadStates.waiting_for_quality)

@dp.callback_query(F.data.startswith("quality:"))
async def handle_quality(callback: types.CallbackQuery, state: FSMContext):
    format_id = callback.data.split("quality:", 1)[1]
    url = user_urls.get(callback.from_user.id)

    if not url:
        await callback.answer("Ссылка устарела, отправь снова.")
        return

    await callback.message.edit_text("⏳ Скачиваю видео, подожди...")
    await callback.answer()

    try:
        file_path = await asyncio.get_event_loop().run_in_executor(
            None, lambda: asyncio.run(download_video(url, format_id))
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка: {e}\n\nПопробуй другое качество.")
        return

    try:
        file_size = os.path.getsize(file_path)
        if file_size > 50 * 1024 * 1024:
            await callback.message.edit_text(
                "⚠️ Видео слишком большое (>50MB) для отправки через Telegram.\n"
                "Попробуй выбрать качество ниже."
            )
            os.remove(file_path)
            return

        await callback.message.edit_text("📤 Отправляю видео...")
        video = FSInputFile(file_path)
        await bot.send_video(
            callback.from_user.id,
            video=video,
            caption="✅ Готово! Отправь новую ссылку для скачивания."
        )
        await callback.message.delete()
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка отправки: {e}")
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)

    await state.set_state(DownloadStates.waiting_for_url)

@dp.message()
async def handle_other(message: types.Message, state: FSMContext):
    await message.answer("Отправь мне ссылку на видео из YouTube, TikTok или Instagram 👇")
    await state.set_state(DownloadStates.waiting_for_url)

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
