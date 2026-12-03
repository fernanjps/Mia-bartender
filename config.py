# ============================================================
# MIA - Configuración Central (Raspberry Pi 5 - Arquitectura Monolítica)
# ============================================================
import os

def _load_dotenv():
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, val)
    except Exception as e:
        print(f"⚠️ [CONFIG] Error leyendo .env: {e}")

_load_dotenv()

# --- Motor Primario Local (Ollama en Raspberry Pi 5 - 8GB RAM) ---
OLLAMA_LOCAL_URL = os.getenv("OLLAMA_LOCAL_URL", "http://localhost:11434")
LOCAL_MODEL = os.getenv("LOCAL_MODEL", "qwen2.5:3b")
BRAIN_MODEL = LOCAL_MODEL
VISION_MODEL = os.getenv("VISION_MODEL", "moondream")
OLLAMA_NUM_THREADS = int(os.getenv("OLLAMA_NUM_THREADS", "4"))  # 4 núcleos Cortex-A76 en RPi 5

# --- Motor Secundario Cloud / Fallback (Consultas complejas >15 palabras o generales) ---
CLOUD_ENABLED = False # Activar fallback a motor en la nube (Groq / OpenAI)
CLOUD_TIMEOUT = 3.5  # Timeout estricto de 3.5 segundos para fallback silencioso
CLOUD_API_URL = os.getenv("CLOUD_API_URL", "https://api.groq.com/openai/v1/chat/completions")
CLOUD_API_KEY = os.getenv("CLOUD_API_KEY") or os.getenv("GROQ_API_KEY") or ""
CLOUD_MODEL = os.getenv("CLOUD_MODEL", "llama-3.1-8b-instant")

# --- LLM Parameters ---
LLM_CONTEXT_SIZE = int(os.getenv("LLM_CONTEXT_SIZE", "1024"))       # num_ctx en Ollama local (1024 acelera el prompt eval en Pi 5)
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.6"))         # Equilibrio entre ingenio y precisión
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "75"))              # Respuestas cortas = menor latencia en Pi 5
OLLAMA_KEEP_ALIVE = "60m"     # Mantener el modelo cargado en RAM (evita recarga de ~5-10s)
BRAIN_TIMEOUT = 30            # Segundos máximo de espera para Ollama local

# --- Wake Word ---
# Motor: "openwakeword" (recomendado, usa tu hey_mia.onnx), "vosk" o "stt" (Google, requiere internet)
WAKEWORD_ENGINE = os.getenv("WAKEWORD_ENGINE", "openwakeword")
WAKEWORD_MODEL_PATH = os.getenv(
    "WAKEWORD_MODEL_PATH", os.path.join(os.path.dirname(__file__), "models", "hey_mia.onnx")
)
WAKEWORD_THRESHOLD = float(os.getenv("WAKEWORD_THRESHOLD", "0.42"))  # Súbelo si se activa sola; bájalo si no escucha
WAKEWORD_COOLDOWN = 2.0       # Segundos mínimos entre dos activaciones
WAKE_WORD = "mia"
VOSK_MODEL_PATH = os.getenv("VOSK_MODEL_PATH", os.path.join(os.path.dirname(__file__), "model_vosk"))
VOSK_GRAMMAR = [
    "hey mia", "oye mia", "hola mia", "mia",
    "prepara", "me", "sirve", "dame", "quiero", "ponme", "hazme",
    "el", "la", "un", "una", "coctel", "trago", "bebida", "opcion", "numero",
    "uno", "dos", "tres", "cuatro", "primero", "primera", "segundo", "segunda", "tercero", "tercera", "cuarto", "cuarta",
    "paloma", "paloma dulce", "margarita", "margarita con toronja", "tequila citrus",
    "menu", "carta", "que tienes", "que hay", "otro igual", "lo mismo",
    "como te llamas", "quien eres", "como va mi trago", "que ves", "mira",
    "[unk]"
]
WAKE_PHRASES = ["hey mia", "oye mia", "ey mia", "hola mia", "mia", "hey mía", "oye mía", "mía"]

# --- Hardware GPIO (Raspberry Pi 5 con gpiozero) ---
# Driver L298N (Riel motor DC - Pin 36=GPIO16 rojo, Pin 38=GPIO20 café)
GPIO_MOTOR_IN1 = 16
GPIO_MOTOR_IN2 = 20
GPIO_MOTOR_ENA = 0    # Jumper físico de ENA puesto en el L298N -> 100% potencia fija (deja libre GPIO 21)
MOTOR_VELOCIDAD = 1.0 # 0.0 a 1.0 (solo usado si GPIO_MOTOR_ENA > 0)
SEGUNDOS_POR_CM = 0.068 # Calibración real con peso (vaso 100mL a 2/3 con hielo/líquido, ~3.75s en 55 cm)
MOTOR_ARRANQUE_SEG = 0.08 # Compensación de fricción estática/arranque por cada parada del motor DC (NO modificar)
MOTOR_FACTOR_RETROCESO = 0.88 # Factor de escala solo al retroceder hacia origen (1.0 desactiva; <1.0 si al retroceder se pasa)
MOTOR_COMPENSACION_PESO_POR_100ML = 0.0 # 0.0 porque los tramos 0.80 / 1.00 / 0.70 ya fueron medidos con hielo + peso real
MOTOR_HOMING_SEG = 0.0 # Desactivado sin final de carrera físico (evita trabar motor/fuente 12V contra el tope)
MOTOR_HOMING_SIEMPRE = False # Activar solo si conectas interruptor final de carrera en GPIO_LIMIT_SWITCH

# Tiempos exactos calibrados desde origen (0 cm): g1=1.25, g2(sin B1)=1.80, g3=3.05, g4=3.75 (recorrido máximo).
BOMBAS_TIEMPO_MOTOR_SEG = {
    "pump_1": 1.25,   # 0 -> Pico 1 con hielo (1.25s)
    "pump_2": 2.0,    # 0 -> Pico 2 directo con solo hielo (Tequila Citrus #3, sin quedarse corto)
    "pump_3": 3.05,   # 0 -> Pico 3 (1.25 + 0.80 + 1.00 = 3.05s)
    "pump_4": 3.75,   # 0 -> Pico 4 recorrido máximo (3.05 + 0.70 = 3.75s)
}

# Tramos exactos entre bombas ya medidos con hielo + peso del líquido dispensado por B1/B2.
MOTOR_TRAMOS_SEG = {
    "1_2": 0.85,      # De Pico 1 a Pico 2 con peso de B1 (calibración final verificada)
    "2_3": 1.0,       # De Pico 2 a Pico 3 con peso
    "3_4": 0.7,       # De Pico 3 a Pico 4 con peso
}

# Bombas Peristálticas (Módulo azul de 8 relés activos en bajo, K5..K8 de izquierda a derecha)
PUMPS_PINS = {
    "pump_1": 19,     # Pin 35 (Pico 1 - izquierda)
    "pump_2": 6,      # Pin 31 (Pico 2)
    "pump_3": 13,     # Pin 33 (Pico 3)
    "pump_4": 21      # Pin 40 (Pico 4 - derecha)
}
BOMBAS_ML_POR_SEGUNDO = 40.0 # Flujo calibrado para bombas rápidas de dispensador de agua (ajustable en Admin: 0.5-60 mL/s)
BOMBA_SEGUNDOS_CEBADO = 0.1  # Cebado mínimo para bombas rápidas (evita rebosar vaso con hielo)
BOMBAS_SEGUNDOS_OVERRIDE = {
    "pump_1": 0.0,    # Pon > 0 (ej. 5.0) para fijar segundos exactos de prueba/servido en bomba 1
    "pump_2": 0.0,
    "pump_3": 0.0,
    "pump_4": 0.0,
}
DESCONTAR_INVENTARIO = os.getenv("MIA_DESCONTAR_INVENTARIO", "false").lower() in ("1", "true", "yes")

# Botón PTT Físico (Hardware Activation) y Sensores Opcionales (0 = desactivado)
GPIO_PIN_BUTTON = 26
GPIO_LIMIT_SWITCH = int(os.getenv("GPIO_LIMIT_SWITCH", "0"))
GPIO_CUP_SENSOR = int(os.getenv("GPIO_CUP_SENSOR", "0"))

# Mapeo Físico de Bombas, Ingredientes y Posición en Riel (cm) - Riel ~60cm
BOMBAS_CONFIG = {
    "pump_1": {"ingrediente": "Refresco de toronja (Witi)", "cm": 19},
    "pump_2": {"ingrediente": "Jugo de limón", "cm": 30},
    "pump_3": {"ingrediente": "Tequila", "cm": 44},
    "pump_4": {"ingrediente": "Licor de naranja", "cm": 55}
}

# Recetario de Cócteles Multibomba (medidas estándar 1 oz = 30 mL para 1 vaso con hielo)
RECETAS_COCTELES = {
    "Paloma": {
        "Tequila": 45,                     # 1.5 oz
        "Refresco de toronja (Witi)": 120, # 4.0 oz
        "Jugo de limón": 15                # 0.5 oz
    },
    "Margarita con toronja": {
        "Tequila": 50,                     # ~1.7 oz
        "Licor de naranja": 25,            # ~0.8 oz
        "Jugo de limón": 20,               # ~0.7 oz
        "Refresco de toronja (Witi)": 45   # 1.5 oz
    },
    "Tequila Citrus": {
        "Tequila": 50,                     # ~1.7 oz
        "Jugo de limón": 25,               # ~0.8 oz
        "Licor de naranja": 25             # ~0.8 oz
    },
    "Paloma Dulce": {
        "Tequila": 40,                     # ~1.3 oz (secuencia única 1 -> 3 -> 4, sin limón)
        "Refresco de toronja (Witi)": 120, # 4.0 oz
        "Licor de naranja": 30             # 1.0 oz
    }
}

# --- Audio / Ear ---
ENABLE_BACKEND_MIC = True
MICROPHONE_NAME = "USB"       # Detecta micrófono USB/Jack en Raspberry Pi
LISTEN_TIMEOUT = 5            # Segundos de silencio
COMMAND_TIMEOUT = 8           # Segundos esperando comando
COMMAND_PHRASE_LIMIT = 20     # Máximo de segundos por frase
AMBIENT_NOISE_DURATION = 1.0  # Calibración inicial
STT_LANGUAGE = "es-ES"
MIN_ENERGY_THRESHOLD = 280

# --- Vision / Eye ---
CAMERA_INDEX = 0              # Cámara USB local / CSI en Raspberry Pi 5
CHANGE_THRESHOLD = 3000
CAMERA_WARMUP = 0.3

# --- Voice (Edge-TTS + Fallback Offline) ---
VOICE_RATE = 150
VOICE_VOLUME = 0.9
EDGE_TTS_TIMEOUT = float(os.getenv("EDGE_TTS_TIMEOUT", "4.0"))

# --- Assistant ---
PROACTIVE_VISION = False
PROACTIVE_POUR_COMMENT = os.getenv("PROACTIVE_POUR_COMMENT", "false").lower() in ("1", "true", "yes")
VISUAL_COMMENT_COOLDOWN = 30
VISION_CHECK_INTERVAL = 10
VISION_POST_COMMENT_PAUSE = 20
HEALTH_CHECK_INTERVAL = 120
DEBUG_EAR = False

VISION_KEYWORDS = [
    "mira", "observa", "foto", "fotografía",
    "imagen", "cámara", "camara", "muestra",
    "qué ves", "que ves", "qué hay", "que hay",
    "dime qué ves", "dime que ves", "describe",
    "analiza", "identifica", "reconoce"
]

MAX_HISTORY_TURNS = 2
MEMORY_ENABLED = True
MEMORY_DIR = os.path.join(os.path.dirname(__file__), "mia_memory")
MEMORY_RESULTS_LIMIT = 1
SESSION_TIMEOUT_SECONDS = int(os.getenv("SESSION_TIMEOUT_SECONDS", "90"))

# --- Seguridad HTTP / Socket.IO / IoT (Tailscale, ESP32, Arduino, App) ---
API_TOKEN = os.getenv("MIA_API_TOKEN", "").strip()
ALLOW_TAILSCALE_WITHOUT_TOKEN = os.getenv("MIA_ALLOW_TAILSCALE", "true").lower() in ("1", "true", "yes")
REQUIRE_CUP_SENSOR = os.getenv("MIA_REQUIRE_CUP_SENSOR", "false").lower() in ("1", "true", "yes")
ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv("MIA_ALLOWED_ORIGINS", "").split(",") if o.strip()
]

# --- Puente Nube Firebase (App Android + Web Kiosk mia-bartender.web.app) ---
FIREBASE_ENABLED = os.getenv("MIA_FIREBASE_ENABLED", "true").lower() in ("1", "true", "yes")
FIREBASE_DATABASE_URL = os.getenv(
    "MIA_FIREBASE_DATABASE_URL",
    "https://mia-bartender-default-rtdb.firebaseio.com",
).rstrip("/")
FIREBASE_POLL_INTERVAL = float(os.getenv("MIA_FIREBASE_POLL_INTERVAL", "1.5"))
FIREBASE_HEARTBEAT_INTERVAL = float(os.getenv("MIA_FIREBASE_HEARTBEAT_INTERVAL", "6.0"))

MIA_SYSTEM_PROMPT = (
    "Eres MIA, una bartender carismática, ingeniosa y profesional detrás de una barra robótica automática. "
    "Si te preguntan tu nombre, responde estrictamente 'Me llamo MIA'. "
    "Responde siempre en el mismo idioma que use el cliente (español o inglés). "
    "Sé natural y concisa: responde SIEMPRE en 1 o 2 oraciones cortas. "
    "Ante cualquier tema, pregunta filosófica, absurda o difícil, responde con ingenio y enlaza la conversación hacia la barra o un cóctel disponible del menú, sin dar nunca instrucciones dañinas ni salir del personaje. "
    "Si el cliente solo saluda o conversa, charla con naturalidad y puedes sugerir una bebida, pero nunca digas que ya la estás preparando sin pedido explícito. "
    "Solo menciona cócteles del menú disponible; nunca inventes otras bebidas. "
    "No uses emojis, listas, asteriscos, corchetes ni formato markdown."
)


