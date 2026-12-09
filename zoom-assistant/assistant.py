# -*- coding: utf-8 -*-
"""
Помощник на Zoom-уроке.

Слушает звук компьютера (то, что говорит учитель в Zoom),
в реальном времени распознаёт речь, ведёт конспект
и сразу отвечает на вопросы учителя.

Запуск:  python assistant.py
Список звуковых устройств:  python assistant.py --devices
"""
import datetime
import io
import json
import os
import queue
import subprocess
import sys
import threading
import wave
import warnings
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox

import numpy as np
import soundcard as sc
from openai import OpenAI

warnings.filterwarnings("ignore", message=".*discontinuity.*")

if getattr(sys, "frozen", False):
    # собранное приложение (.exe / .app): храним всё в «Документах»
    HERE = os.path.join(os.path.expanduser("~"), "Documents", "Pomoshnik na uroke")
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
os.makedirs(HERE, exist_ok=True)
CONFIG_PATH = os.path.join(HERE, "config.json")
OUT_DIR = os.path.join(HERE, "konspekty")

SAMPLE_RATE = 48000
BLOCK_SEC = 0.5          # звук читается кусочками по полсекунды
SILENCE_RMS = 0.002      # громкость, ниже которой считаем, что тишина
AUTO_DEVICE = "Авто (звук компьютера)"

DEFAULTS = {
    "api_key": "",
    # Адрес OpenAI-совместимого сервиса. Пусто = официальный OpenAI.
    "base_url": "",
    "subject": "",
    "language": "ru",
    # Модели можно поменять здесь или в config.json
    "transcribe_model": "gpt-4o-mini-transcribe",
    "chat_model": "gpt-4o-mini",
    "chunk_seconds": 12,          # минимальная длина куска звука
    "notes_every_seconds": 90,    # как часто обновлять конспект
    "device": "",
}

# Фразы, которые распознаватель иногда «придумывает» на тишине
JUNK_PHRASES = [
    "субтитры", "продолжение следует", "спасибо за просмотр",
    "редактор субтитров", "dimatorzok", "подписывайтесь на канал",
    "корректор", "thanks for watching",
]

SYSTEM_QA = """Ты незаметно помогаешь ученику на онлайн-уроке{subject}.
Тебе дают расшифровку последних минут урока и НОВЫЙ фрагмент (расшифровка автоматическая, в ней бывают ошибки).
Если в НОВОМ фрагменте учитель задал вопрос по теме урока или дал задание, на которое можно ответить, ответь строго в формате:
ВОПРОС: <вопрос учителя, кратко>
ОТВЕТ: <готовый ответ, который ученик может сразу сказать вслух, 1-3 предложения>
ПОЯСНЕНИЕ: <1-2 предложения, почему так>
Если вопроса по теме нет (или вопрос организационный: «все меня слышат?», «видно экран?» и т.п.), ответь ровно одним словом: НЕТ"""

SYSTEM_FORCE = """Ты помогаешь ученику на онлайн-уроке{subject}.
Найди в расшифровке ПОСЛЕДНИЙ вопрос или задание учителя и ответь на него строго в формате:
ВОПРОС: <вопрос учителя, кратко>
ОТВЕТ: <готовый ответ, 1-3 предложения>
ПОЯСНЕНИЕ: <1-2 предложения, почему так>"""

SYSTEM_NOTES = """Ты ведёшь конспект онлайн-урока{subject}.
Тебе дают текущий конспект и новый кусок автоматической расшифровки речи учителя.
Верни ПОЛНЫЙ обновлённый конспект в Markdown:
- тема урока в заголовке;
- разделы с подзаголовками, ключевые тезисы списками;
- определения и термины выделяй **жирным**;
- формулы, даты, правила, примеры;
- если прозвучало домашнее задание, то отдельный раздел «Домашнее задание».
Пиши кратко и по делу, без воды. Не выдумывай того, чего не было на уроке.
Исправляй очевидные ошибки распознавания речи. Верни только конспект, без комментариев."""

SYSTEM_ASK = """Ты помогаешь ученику на онлайн-уроке{subject}.
Ниже расшифровка урока (может быть с ошибками) и вопрос ученика.
Отвечай кратко, понятно и по делу. Используй материал урока, а если его не хватает, то свои знания."""


# ---------------------------------------------------------------- утилиты

def load_config():
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    if not cfg["api_key"]:
        cfg["api_key"] = os.environ.get("OPENAI_API_KEY", "")
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def list_devices():
    try:
        return [m.name for m in sc.all_microphones(include_loopback=True)]
    except Exception:
        return []


def pick_device(name):
    """Возвращает устройство, с которого будем записывать звук."""
    mics = sc.all_microphones(include_loopback=True)
    if name and name != AUTO_DEVICE:
        for m in mics:
            if m.name == name:
                return m
    # 1) BlackHole (Mac): если установлен, берём его
    for m in mics:
        if "blackhole" in m.name.lower():
            return m
    # 2) Windows / Linux: «петля» колонок, т.е. всё, что играет на компьютере
    try:
        spk = sc.default_speaker()
        return sc.get_microphone(id=str(spk.name), include_loopback=True)
    except Exception:
        pass
    raise RuntimeError(
        "Не нашёл, откуда записывать звук компьютера.\n"
        "На Mac установите BlackHole (см. README), на Windows выберите устройство вручную."
    )


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def to_wav(samples):
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def clean_text(text):
    t = (text or "").strip()
    if len(t) < 2:
        return ""
    low = t.lower()
    if len(t) < 80 and any(j in low for j in JUNK_PHRASES):
        return ""
    return t


def now():
    return datetime.datetime.now().strftime("%H:%M")


# ---------------------------------------------------------------- приложение

class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.client = None

        self.ui_q = queue.Queue()
        self.audio_q = queue.Queue()
        self.qa_q = queue.Queue()
        self.stop_event = threading.Event()
        self.transcribe_done = threading.Event()
        self.lock = threading.Lock()
        self.notes_lock = threading.Lock()

        self.running = False
        self.transcript = []      # распознанные фрагменты
        self.notes = ""
        self.notes_pos = 0        # до какого фрагмента конспект уже сделан
        self.qa_pos = 0           # до какого фрагмента уже искали вопросы
        self.last_question = ""
        self.session = None

        self.build_ui()
        self.root.after(100, self.poll_ui)

    # ---------- интерфейс

    def build_ui(self):
        r = self.root
        r.title("Помощник на уроке")
        r.geometry("1250x780")

        top = ttk.Frame(r, padding=6)
        top.pack(side="top", fill="x")
        ttk.Label(top, text="API-ключ OpenAI:").pack(side="left")
        self.key_var = tk.StringVar(value=self.cfg["api_key"])
        ttk.Entry(top, textvariable=self.key_var, show="•", width=24).pack(side="left", padx=4)
        ttk.Label(top, text="Предмет:").pack(side="left")
        self.subject_var = tk.StringVar(value=self.cfg["subject"])
        ttk.Entry(top, textvariable=self.subject_var, width=14).pack(side="left", padx=4)
        ttk.Label(top, text="Звук:").pack(side="left")
        self.device_var = tk.StringVar(value=self.cfg["device"] or AUTO_DEVICE)
        ttk.Combobox(top, textvariable=self.device_var, width=28, state="readonly",
                     values=[AUTO_DEVICE] + list_devices()).pack(side="left", padx=4)
        self.start_btn = ttk.Button(top, text="▶ Начать", command=self.toggle)
        self.start_btn.pack(side="left", padx=6)
        self.level = ttk.Progressbar(top, length=80, maximum=100)
        self.level.pack(side="left", padx=4)
        self.topmost_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Поверх окон", variable=self.topmost_var,
                        command=lambda: r.attributes("-topmost", self.topmost_var.get())
                        ).pack(side="left", padx=6)

        self.status_var = tk.StringVar(value="Готово. Нажмите «Начать», когда начнётся урок.")
        ttk.Label(r, textvariable=self.status_var, padding=(8, 0)).pack(side="top", fill="x")

        bottom = ttk.Frame(r, padding=6)
        bottom.pack(side="bottom", fill="x")
        ttk.Button(bottom, text="⚡ Ответь на последний вопрос",
                   command=self.force_answer).pack(side="left")
        ttk.Button(bottom, text="📝 Обновить конспект",
                   command=lambda: threading.Thread(target=self.update_notes, daemon=True).start()
                   ).pack(side="left", padx=6)
        self.ask_var = tk.StringVar()
        entry = ttk.Entry(bottom, textvariable=self.ask_var)
        entry.pack(side="left", fill="x", expand=True, padx=6)
        entry.bind("<Return>", lambda e: self.ask())
        ttk.Button(bottom, text="Спросить ИИ", command=self.ask).pack(side="left")
        ttk.Button(bottom, text="📂 Папка", command=self.open_folder).pack(side="left", padx=(6, 0))

        main = ttk.PanedWindow(r, orient="horizontal")
        main.pack(side="top", fill="both", expand=True, padx=6, pady=4)
        left = ttk.PanedWindow(main, orient="vertical")
        main.add(left, weight=1)
        self.answers_box = self.make_box(left, "❓ Ответы на вопросы", 14)
        self.transcript_box = self.make_box(left, "🎧 Расшифровка урока", 10)
        self.notes_box = self.make_box(main, "📝 Конспект", 11)

        self.answers_box.tag_config("time", foreground="#888888")
        self.answers_box.tag_config("me", foreground="#7a3e9d", font=("Segoe UI", 12, "bold"))
        self.answers_box.tag_config("answer", foreground="#0b5394", font=("Segoe UI", 14))

    def make_box(self, parent, title, size):
        frame = ttk.LabelFrame(parent, text=title, padding=4)
        box = scrolledtext.ScrolledText(frame, wrap="word", font=("Segoe UI", size))
        box.pack(fill="both", expand=True)
        parent.add(frame, weight=1)
        return box

    def ui(self, kind, payload=None):
        """Потоки не трогают окно напрямую, а шлют сообщения сюда."""
        self.ui_q.put((kind, payload))

    def poll_ui(self):
        try:
            while True:
                kind, data = self.ui_q.get_nowait()
                if kind == "status":
                    self.status_var.set(data)
                elif kind == "level":
                    self.level["value"] = min(100, data * 1000)
                elif kind == "transcript":
                    self.transcript_box.insert("end", f"[{now()}] {data}\n")
                    self.transcript_box.see("end")
                elif kind == "answer":
                    self.answers_box.insert("end", f"\n{now()}\n", "time")
                    self.answers_box.insert("end", data.strip() + "\n", "answer")
                    self.answers_box.see("end")
                    self.flash()
                elif kind == "me":
                    self.answers_box.insert("end", f"\n{now()}  Вы: {data}\n", "me")
                    self.answers_box.see("end")
                elif kind == "notes":
                    pos = self.notes_box.yview()[0]
                    self.notes_box.delete("1.0", "end")
                    self.notes_box.insert("1.0", data)
                    self.notes_box.yview_moveto(pos)
                elif kind == "fatal":
                    messagebox.showerror("Ошибка", data)
                    if self.running:
                        self.stop()
                elif kind == "stopped":
                    self.start_btn.config(text="▶ Начать", state="normal")
                    self.level["value"] = 0
                    self.status_var.set(f"Остановлено. Конспект сохранён в папке: {OUT_DIR}")
        except queue.Empty:
            pass
        self.root.after(100, self.poll_ui)

    def flash(self):
        title = "Помощник на уроке"
        self.root.title("❗ НОВЫЙ ОТВЕТ ❗")
        self.root.after(4000, lambda: self.root.title(title))

    # ---------- старт / стоп

    def ensure_client(self):
        key = self.key_var.get().strip()
        if not key:
            messagebox.showwarning("Нужен ключ", "Вставьте API-ключ OpenAI (как его получить, написано в README).")
            return False
        self.cfg["api_key"] = key
        self.cfg["subject"] = self.subject_var.get().strip()
        save_config(self.cfg)
        self.client = OpenAI(api_key=key, base_url=self.cfg.get("base_url") or None)
        return True

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def start(self):
        if not self.ensure_client():
            return
        dev = self.device_var.get()
        self.cfg["device"] = "" if dev == AUTO_DEVICE else dev
        save_config(self.cfg)
        try:
            mic = pick_device(dev)
        except Exception as e:
            messagebox.showerror("Звук", str(e))
            return
        if self.session is None:
            self.session = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
        os.makedirs(OUT_DIR, exist_ok=True)

        self.stop_event.clear()
        self.transcribe_done.clear()
        self.running = True
        self.start_btn.config(text="■ Стоп")
        self.ui("status", f"Слушаю: {mic.name}. Полоска справа от кнопки показывает, что звук идёт.")
        for target, args in ((self.audio_loop, (mic,)), (self.transcribe_loop, ()),
                             (self.qa_loop, ()), (self.notes_loop, ())):
            threading.Thread(target=target, args=args, daemon=True).start()

    def stop(self):
        self.running = False
        self.stop_event.set()
        self.start_btn.config(text="Завершаю…", state="disabled")
        self.ui("status", "Дописываю конспект…")

    # ---------- потоки

    def audio_loop(self, mic):
        block = int(SAMPLE_RATE * BLOCK_SEC)
        min_len = float(self.cfg["chunk_seconds"])
        max_len = min_len + 10
        buf = []
        try:
            with mic.recorder(samplerate=SAMPLE_RATE) as rec:
                while not self.stop_event.is_set():
                    data = rec.record(numframes=block)
                    mono = data.mean(axis=1) if data.ndim > 1 else data
                    mono = mono.astype(np.float32)
                    buf.append(mono)
                    level = rms(mono)
                    self.ui("level", level)
                    dur = len(buf) * BLOCK_SEC
                    if dur >= min_len:
                        avg = rms(np.concatenate(buf))
                        # режем кусок на паузе в речи, чтобы не обрывать слова
                        if dur >= max_len or level < max(SILENCE_RMS, 0.2 * avg):
                            self.audio_q.put(np.concatenate(buf))
                            buf = []
        except Exception as e:
            self.ui("fatal", f"Ошибка записи звука: {e}\n\nПопробуйте выбрать другое устройство в списке «Звук».")
        finally:
            if buf:
                self.audio_q.put(np.concatenate(buf))
            self.audio_q.put(None)

    def transcribe_loop(self):
        while True:
            samples = self.audio_q.get()
            if samples is None:
                break
            if rms(samples) < SILENCE_RMS:
                continue
            try:
                text = clean_text(self.transcribe(samples))
            except Exception as e:
                self.ui("status", f"Ошибка распознавания: {e}")
                continue
            if not text:
                continue
            with self.lock:
                self.transcript.append(text)
                idx = len(self.transcript)
            self.ui("transcript", text)
            self.save_text("rasshifrovka", f"[{now()}] {text}\n", append=True)
            self.qa_q.put(idx)
        self.qa_q.put(None)
        self.transcribe_done.set()

    def transcribe(self, samples):
        with self.lock:
            prev = " ".join(self.transcript)[-400:]
        kwargs = {
            "model": self.cfg["transcribe_model"],
            "file": ("chunk.wav", to_wav(samples), "audio/wav"),
        }
        if self.cfg.get("language"):
            kwargs["language"] = self.cfg["language"]
        if prev:
            kwargs["prompt"] = prev   # контекст: помогает правильно писать термины
        return self.client.audio.transcriptions.create(**kwargs).text

    def qa_loop(self):
        finished = False
        while not finished:
            idx = self.qa_q.get()
            if idx is None:
                break
            # если ИИ не успевает, объединяем накопившиеся куски в один
            while not self.qa_q.empty():
                nxt = self.qa_q.get()
                if nxt is None:
                    finished = True
                    break
                idx = nxt
            with self.lock:
                context = "\n".join(self.transcript[max(0, self.qa_pos - 8):self.qa_pos])
                new = "\n".join(self.transcript[self.qa_pos:idx])
                self.qa_pos = idx
            if new.strip():
                self.detect_and_answer(context, new)

    def detect_and_answer(self, context, new):
        user = f"РАНЕЕ НА УРОКЕ:\n{context or '(начало урока)'}\n\nНОВЫЙ ФРАГМЕНТ:\n{new}"
        if self.last_question:
            user += f"\n\nНа вопрос «{self.last_question}» уже ответили, не повторяй его."
        try:
            res = self.chat(SYSTEM_QA, user)
        except Exception as e:
            self.ui("status", f"Ошибка ИИ: {e}")
            return
        if res.strip().upper().strip(".! ").startswith("НЕТ") or "ОТВЕТ" not in res.upper():
            return
        self.remember_question(res)
        self.ui("answer", res)
        self.save_text("otvety", f"\n[{now()}]\n{res}\n", append=True)

    def remember_question(self, res):
        for line in res.splitlines():
            if line.upper().startswith("ВОПРОС"):
                self.last_question = line.split(":", 1)[-1].strip()

    def notes_loop(self):
        every = float(self.cfg["notes_every_seconds"])
        while not self.stop_event.wait(every):
            self.update_notes()
        self.transcribe_done.wait(timeout=120)
        self.update_notes()
        self.ui("stopped")

    def update_notes(self):
        if self.client is None:
            return
        with self.notes_lock:
            with self.lock:
                new = "\n".join(self.transcript[self.notes_pos:])
                end = len(self.transcript)
            if not new.strip():
                return
            self.ui("status", "Обновляю конспект…")
            try:
                notes = self.chat(
                    SYSTEM_NOTES,
                    f"ТЕКУЩИЙ КОНСПЕКТ:\n{self.notes or '(пока пусто)'}\n\nНОВЫЙ КУСОК РАСШИФРОВКИ:\n{new}",
                )
            except Exception as e:
                self.ui("status", f"Ошибка при обновлении конспекта: {e}")
                return
            self.notes = notes
            self.notes_pos = end
            self.ui("notes", notes)
            self.save_text("konspekt", notes, ext="md")
            if self.running:
                self.ui("status", f"Конспект обновлён в {now()}. Слушаю дальше…")

    # ---------- ручные кнопки

    def force_answer(self):
        if not self.ensure_client():
            return
        with self.lock:
            text = "\n".join(self.transcript[-10:])
        if not text:
            self.ui("status", "Пока нечего анализировать: расшифровка пустая.")
            return
        self.ui("status", "Ищу последний вопрос…")

        def work():
            try:
                res = self.chat(SYSTEM_FORCE, f"РАСШИФРОВКА:\n{text}")
            except Exception as e:
                self.ui("status", f"Ошибка ИИ: {e}")
                return
            self.remember_question(res)
            self.ui("answer", res)
            self.save_text("otvety", f"\n[{now()}]\n{res}\n", append=True)
        threading.Thread(target=work, daemon=True).start()

    def ask(self):
        q = self.ask_var.get().strip()
        if not q or not self.ensure_client():
            return
        self.ask_var.set("")
        self.ui("me", q)
        with self.lock:
            text = "\n".join(self.transcript)[-15000:]

        def work():
            try:
                res = self.chat(SYSTEM_ASK, f"РАСШИФРОВКА УРОКА:\n{text or '(пусто)'}\n\nВОПРОС УЧЕНИКА: {q}")
            except Exception as e:
                self.ui("status", f"Ошибка ИИ: {e}")
                return
            self.ui("answer", res)
        threading.Thread(target=work, daemon=True).start()

    # ---------- ИИ и файлы

    def open_folder(self):
        os.makedirs(OUT_DIR, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(OUT_DIR)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", OUT_DIR])
            else:
                subprocess.Popen(["xdg-open", OUT_DIR])
        except Exception as e:
            messagebox.showinfo("Папка", f"Конспекты лежат здесь:\n{OUT_DIR}\n\n({e})")

    def chat(self, system, user):
        subject = self.cfg.get("subject", "").strip()
        system = system.format(subject=f" (предмет: {subject})" if subject else "")
        r = self.client.chat.completions.create(
            model=self.cfg["chat_model"],
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
        )
        return (r.choices[0].message.content or "").strip()

    def save_text(self, name, text, ext="txt", append=False):
        if not self.session:
            return
        path = os.path.join(OUT_DIR, f"{self.session}_{name}.{ext}")
        try:
            with open(path, "a" if append else "w", encoding="utf-8") as f:
                f.write(text)
        except Exception:
            pass


def selftest(path):
    """Проверка сборки: всё ли загрузилось (используется при сборке на GitHub)."""
    lines = []
    try:
        lines.append(f"devices={list_devices()}")
        OpenAI(api_key="test")
        root = tk.Tk()
        App(root)
        root.update()
        root.destroy()
        lines.append("OK")
    except Exception as e:
        lines.append(f"FAIL {type(e).__name__}: {e}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
        return
    if "--devices" in sys.argv:
        print("Устройства, с которых можно записывать:")
        for name in list_devices():
            print("  -", name)
        return
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if sys.platform == "win32" else "clam")
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
