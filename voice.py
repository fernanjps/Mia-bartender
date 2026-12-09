import threading
import asyncio
import edge_tts
import base64
import io
import os
import re
import shutil
import subprocess
import tempfile
import time
import wave
from queue import Queue
from config import EDGE_TTS_TIMEOUT
try:
    from config import VOICE_USE_LOCAL_PIPER_FIRST
except ImportError:
    VOICE_USE_LOCAL_PIPER_FIRST = True

try:
    from piper import PiperVoice
    PIPER_AVAILABLE = True
except Exception:
    PiperVoice = None
    PIPER_AVAILABLE = False

ENGLISH_WORDS = {
    "the", "is", "are", "you", "your", "i", "im", "i'm", "my", "we", "they",
    "it", "this", "that", "what", "who", "where", "can", "could", "would",
    "like", "want", "please", "sure", "preparing", "here", "drink", "cocktail",
    "today", "ready", "name", "nice", "meet", "how", "have", "with", "for",
    "and", "hello", "welcome", "serve", "order", "right", "now", "make",
    "give", "poison", "bomb", "allergic", "allergy", "pregnant", "without",
    "water", "beer", "wine", "whiskey", "rum", "menu", "drinks", "tell"
}

SPANISH_WORDS = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "en",
    "que", "para", "por", "con", "sin", "te", "me", "se", "mi", "tu", "su",
    "es", "son", "estoy", "esta", "llamas", "llamo", "nombre", "gusto", "hola",
    "oye", "buenas", "buenos", "preparo", "preparando", "prepara", "preparar",
    "preparame", "sirve", "sirveme", "servir", "dame", "deme", "quiero",
    "quieres", "tienes", "tengo", "puedes", "puedo", "hacer", "hazme", "ponme",
    "bebida", "bebidas", "trago", "tragos", "coctel", "cocteles", "menu",
    "carta", "hoy", "aqui", "gracias", "listo", "lista", "recuerdo", "favor",
    "veneno", "bomba", "alergia", "alergico", "alergica", "embarazada",
    "cerveza", "agua", "vino", "mojito", "ron", "como", "quien", "soy", "eres",
    "si", "no", "algo", "nada", "mas", "muy", "bien", "todo", "todos"
}

def is_english_text(text):
    """Detecta si un texto está en inglés (evitando que el wake word 'Hey MIA' dispare inglés en frases en español)."""
    if not text:
        return False
    # Quitar prefijo/sufijo wake word 'hey mia' que se usa en ambos idiomas
    cleaned = re.sub(r"\b(?:hey|ey|hi)\s+m[ií]a\b", " ", text, flags=re.IGNORECASE)
    # Acentos españoles / ñ / signos de apertura indican español
    has_es_chars = bool(re.search(r"[áéíóúüñ¿¡]", cleaned, flags=re.IGNORECASE))
    words = re.findall(r"\b[a-zA-Z']+\b", cleaned.lower())
    if not words:
        return False
    en_count = sum(1 for w in words if w in ENGLISH_WORDS)
    es_count = sum(1 for w in words if w in SPANISH_WORDS) + (2 if has_es_chars else 0)
    return en_count > es_count and en_count >= 1


class Voice:
    """Síntesis de voz usando Edge-TTS — Genera MP3 y emite a la UI (Bilingüe ES/EN)"""

    def __init__(self):
        self._speech_queue = Queue()
        self.is_speaking = False
        self._running = True
        
        # Callback para emitir el audio Base64 hacia el navegador
        self.on_audio_ready = None
        self.local_playback_check = None
        self._local_proc = None
        self._phrase_cache = {}
        self._cache_lock = threading.Lock()
        self._piper_voices = {}
        self._piper_lock = threading.Lock()
        self._edge_offline_until = 0.0
        self._piper_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "piper")

        self._worker = threading.Thread(
            target=self._process_queue, daemon=True, name="VoiceWorker"
        )
        self._worker.start()
        threading.Thread(
            target=self._prewarm_cache, daemon=True, name="VoicePrewarm"
        ).start()

    def _get_piper_voice(self, is_en=False):
        """Carga y cachea en RAM el modelo neuronal local Piper (voz femenina ES/EN 100% offline)."""
        if not PIPER_AVAILABLE:
            return None
        key = "en" if is_en else "es"
        with self._piper_lock:
            if key in self._piper_voices:
                return self._piper_voices[key]
            model_name = "en_US-amy-medium.onnx" if is_en else "es_MX-claude-high.onnx"
            model_path = os.path.join(self._piper_dir, model_name)
            if not os.path.exists(model_path):
                self._piper_voices[key] = None
                return None
            try:
                t0 = time.time()
                voice = PiperVoice.load(model_path)
                self._piper_voices[key] = voice
                print(f"🎙️ [VOICE] Piper neuronal cargado ({model_name}) en {time.time() - t0:.2f}s (100% offline).")
                return voice
            except Exception as e:
                print(f"⚠️ [VOICE] Error cargando Piper ({model_name}): {e}")
                self._piper_voices[key] = None
                return None

    def _synthesize_piper_wav(self, text, is_en=False):
        """Sintetiza WAV en memoria usando voz neuronal femenina Piper (~0.35s en RPi 5, sin internet)."""
        voice = self._get_piper_voice(is_en=is_en)
        if voice is None:
            return b""
        try:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                voice.synthesize_wav(text, wf)
            return buf.getvalue()
        except Exception as e:
            print(f"⚠️ [VOICE] Error sintetizando con Piper: {e}")
            return b""

    def _synthesize_edge_tts(self, text, voice_name):
        """Sintetiza MP3 con Edge-TTS devolviendo bytes (o b'' si falla/expira)."""
        if time.time() < self._edge_offline_until:
            return b""
        audio_bytes = b""
        try:
            communicate = edge_tts.Communicate(text, voice_name)

            async def get_bytes():
                nonlocal audio_bytes
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio_bytes += chunk["data"]

            asyncio.run(asyncio.wait_for(get_bytes(), timeout=EDGE_TTS_TIMEOUT))
        except Exception as e:
            self._edge_offline_until = time.time() + 45.0
            print(f"⚠️ Edge-TTS sin conexión o lento ({e}). Usando voz neuronal local Piper por 45s...")
            audio_bytes = b""
        return audio_bytes

    def _prewarm_cache(self):
        """Precarga Piper neuronal ES y frases instantáneas (como '¿Sí?') en RAM."""
        self._get_piper_voice(is_en=False)
        for phrase in ("¿Sí?",):
            try:
                voice_name = "es-MX-DaliaNeural"
                audio = b""
                suffix = ".wav"
                if VOICE_USE_LOCAL_PIPER_FIRST and PIPER_AVAILABLE:
                    audio = self._synthesize_piper_wav(phrase, is_en=False)
                if not audio:
                    audio = self._synthesize_edge_tts(phrase, voice_name)
                    suffix = ".mp3"
                if not audio:
                    audio = self._synthesize_offline_wav(phrase, is_en=False)
                    suffix = ".wav"
                if audio:
                    with self._cache_lock:
                        self._phrase_cache[(phrase, voice_name)] = (audio, suffix)
            except Exception:
                pass

    def _stop_local_playback(self):
        proc = self._local_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _play_local_audio(self, audio_bytes, suffix=".mp3"):
        """Reproduce audio localmente por el parlante USB cuando no hay navegador conectado."""
        player = shutil.which("ffplay")
        if player:
            cmd = [player, "-nodisp", "-autoexit", "-loglevel", "quiet"]
        elif suffix == ".wav" and shutil.which("aplay"):
            cmd = [shutil.which("aplay"), "-q"]
        else:
            print("⚠️ [VOICE] No se encontró reproductor local (ffplay/aplay).")
            return False

        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(suffix=suffix)
            os.close(fd)
            with open(tmp_path, "wb") as f:
                f.write(audio_bytes)
            self._local_proc = subprocess.Popen(
                cmd + [tmp_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._local_proc.wait(timeout=25)
            return self._local_proc.returncode == 0
        except Exception as e:
            print(f"⚠️ [VOICE] Error en reproducción local ({player or 'aplay'}): {e}")
            self._stop_local_playback()
            return False
        finally:
            self._local_proc = None
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    def _synthesize_offline_wav(self, text, is_en=False):
        """Respaldo offline: primero voz neuronal femenina Piper (es_MX-claude-high / en_US-amy-medium); si no, espeak-ng."""
        piper_wav = self._synthesize_piper_wav(text, is_en=is_en)
        if piper_wav:
            return piper_wav
        offline_bin = shutil.which("espeak-ng") or shutil.which("espeak")
        if not offline_bin:
            return b""
        tmp_wav = None
        try:
            fd, tmp_wav = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            voice_lang = "en-us+f3" if is_en else "es-419+f3"
            subprocess.run(
                [offline_bin, "-v", voice_lang, "-p", "62", "-s", "160", "-w", tmp_wav, text],
                check=True,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with open(tmp_wav, "rb") as f:
                return f.read()
        except Exception as e:
            print(f"⚠️ Error en TTS offline ({offline_bin}): {e}")
            return b""
        finally:
            if tmp_wav and os.path.exists(tmp_wav):
                try:
                    os.remove(tmp_wav)
                except Exception:
                    pass

    def _speak_sync(self, text):
        """Genera audio con Edge-TTS (o fallback offline espeak-ng / speechSynthesis) y emite a la UI."""
        if not text or not text.strip():
            return

        self.is_speaking = True
        is_en = is_english_text(text)
        voice_name = "en-US-JennyNeural" if is_en else "es-MX-DaliaNeural"
        print(f"🔊 MIA dice [{voice_name}]: {text}")

        audio_bytes = b""
        audio_suffix = ".mp3"
        cache_key = (text.strip(), voice_name)
        with self._cache_lock:
            cached = self._phrase_cache.get(cache_key)
        if cached:
            audio_bytes, audio_suffix = cached
        elif VOICE_USE_LOCAL_PIPER_FIRST and PIPER_AVAILABLE:
            audio_bytes = self._synthesize_piper_wav(text, is_en=is_en)
            if audio_bytes:
                audio_suffix = ".wav"
                if len(text.strip()) <= 16:
                    with self._cache_lock:
                        self._phrase_cache[cache_key] = (audio_bytes, ".wav")
            else:
                audio_bytes = self._synthesize_edge_tts(text, voice_name)
        else:
            audio_bytes = self._synthesize_edge_tts(text, voice_name)
            if audio_bytes and len(text.strip()) <= 16:
                with self._cache_lock:
                    self._phrase_cache[cache_key] = (audio_bytes, ".mp3")

        try:
            if not audio_bytes:
                audio_bytes = self._synthesize_offline_wav(text, is_en=is_en)
                if audio_bytes:
                    audio_suffix = ".wav"

            play_local = bool(self.local_playback_check and self.local_playback_check())
            if audio_bytes and play_local:
                self._play_local_audio(audio_bytes, suffix=audio_suffix)
            elif audio_bytes:
                audio_b64 = base64.b64encode(audio_bytes).decode('utf-8')
                if self.on_audio_ready:
                    self.on_audio_ready(text, audio_b64)
            else:
                # Emitir texto sin audio para que el navegador use window.speechSynthesis offline
                if self.on_audio_ready:
                    self.on_audio_ready(text, "")
        finally:
            self.is_speaking = False

    def speak_async(self, text):
        """Encola el texto para ser procesado sin bloquear"""
        self._speech_queue.put(text)
        
    def clear_queue(self):
        """Vacía la cola de voz para interrupciones"""
        self._stop_local_playback()
        with self._speech_queue.mutex:
            self._speech_queue.queue.clear()


    def wait_until_done(self):
        """Bloquea hasta que todos los elementos en la cola hayan sido procesados por el worker"""
        self._speech_queue.join()

    def _process_queue(self):
        """Thread eterno que procesa la cola"""
        while self._running:
            try:
                text = self._speech_queue.get(timeout=1)
            except Exception:
                continue

            if text is None:
                break

            self._speak_sync(text)
            self._speech_queue.task_done()

    def stop(self):
        """Detiene el worker"""
        self._running = False
        self._stop_local_playback()
        self._speech_queue.put(None)