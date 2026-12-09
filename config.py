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
VISION_ENABLED = os.getenv("MIA_VISION_ENABLED", "false").lower() in ("1", "true", "yes")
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
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "110"))              # Respuestas naturales pero concisas en Pi 5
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
    "prepara", "me", "sirve", "dame", "quiero", "ponme", "hazme", "tienes", "puedes",
    "el", "la", "un", "una", "coctel", "trago", "bebida", "opcion", "numero",
    "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete",
    "primero", "primera", "segundo", "segunda", "tercero", "tercera", "cuarto", "cuarta",
    "quinto", "quinta", "sexto", "sexta", "septimo", "septima",
    "vodka", "toronja", "fizz", "citrus", "tropical", "orange", "natural",
    "destornillador", "screwdriver", "fresh", "zero", "witi", "naranja",
    "vodka toronja fizz", "tropical fizz", "orange citrus", "toronja fresh", "tropical zero", "citrus natural",
    "menu", "carta", "que tienes", "que hay", "otro igual", "lo mismo",
    "como te llamas", "quien eres", "como va mi trago", "que ves", "mira",
    "veneno", "bomba", "cianuro", "acido", "explosivo", "droga", "litros", "galones",
    "alergia", "alérgico", "alérgica", "embarazada", "sin alcohol", "sin limón", "sin vodka",
    "mojito", "cerveza", "whisky", "ron", "vodka", "vino", "agua", "coca", "piña colada", "cuba libre",
    "hola", "gracias", "chiste", "adiós", "detente",
    "[unk]"
]
WAKE_PHRASES = ["hey mia", "oye mia", "ey mia", "hola mia", "mia", "hey mía", "oye mía", "mía"]

# --- Hardware GPIO (Raspberry Pi 5 con gpiozero) ---
# Driver L298N (Riel motor DC - Pin 36=GPIO16 rojo, Pin 38=GPIO20 café)
GPIO_MOTOR_IN1 = 16
GPIO_MOTOR_IN2 = 20
GPIO_MOTOR_ENA = 0    # Jumper físico de ENA puesto en el L298N -> 100% potencia fija (deja libre GPIO 21)
MOTOR_VELOCIDAD = 1.0 # 0.0 a 1.0 (solo usado si GPIO_MOTOR_ENA > 0)
SEGUNDOS_POR_CM = 0.068 # Referencia de respaldo si no hay tiempo en BOMBAS_TIEMPO_MOTOR_SEG
RIEL_LONGITUD_CM = 72   # Recorrido físico ~70-75 cm (dos rieles de impresora unidos)
# --- Compensadores anteriores desactivados (ahora el carro opera en segundos puros desde tope 0 + 0.10s) ---
# MOTOR_ARRANQUE_SEG = 0.09
# MOTOR_FACTOR_RETROCESO = 0.88
# MOTOR_COMPENSACION_PESO_POR_100ML = 0.0
MOTOR_ARRANQUE_SEG = 0.0               # Desactivado: solo tiempo puro en segundos
MOTOR_FACTOR_RETROCESO = 1.0           # Desactivado: retorno 1:1 para llegar siempre al tope 0
MOTOR_COMPENSACION_PESO_POR_100ML = 0.0 # Desactivado
MOTOR_TOPE_EXTRA_SEG = 0.25            # Margen extra al volver a 0 para garantizar tope físico izquierdo
MOTOR_DESPEGUE_TOPE_SEG = 0.10         # Avance fijo de 0.10s tras tocar el tope 0 (punto de arranque exacto)
MOTOR_PRE_PEDIDO_TOPE_SEG = 0.25       # Toque corto al tope 0 antes del primer pedido si aún no se ha fijado origen
CALIBRATION_REVISION = 2 # Contador monotónico de calibración para evitar sobrescrituras al reconectar
MOTOR_HOMING_SEG = 0.0 # Desactivado sin final de carrera físico (evita trabar motor/fuente 12V contra el tope)
MOTOR_HOMING_SIEMPRE = False # Activar solo si conectas interruptor final de carrera en GPIO_LIMIT_SWITCH

# Tiempos exactos calibrados desde origen (0 cm): g1=1.25, g2(sin B1)=2.00, g3=3.05, g4=3.75 (recorrido máximo).
BOMBAS_TIEMPO_MOTOR_SEG = {
    "pump_1": 1.25,   # 0 -> Pico 1 con hielo (1.25s)
    "pump_2": 2.0,    # 0 -> Pico 2 directo con solo hielo (Tequila Citrus #3, sin quedarse corto)
    "pump_3": 3.05,   # 0 -> Pico 3
    "pump_4": 3.75,   # 0 -> Pico 4 recorrido máximo
}

# Tramos exactos entre bombas (preservados de tu última calibración desde el celular).
MOTOR_TRAMOS_SEG = {
    "1_2": 0.8,       # De Pico 1 a Pico 2
    "2_3": 0.8,       # De Pico 2 a Pico 3
    "3_4": 0.65,      # De Pico 3 a Pico 4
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
    "pump_3": {"ingrediente": "Vodka", "cm": 44},
    "pump_4": {"ingrediente": "Jugo de naranja", "cm": 55}
}

# Recetario de Cócteles y Mocktails Multibomba (medidas calibradas para 1 vaso con hielo)
RECETAS_COCTELES = {
    "Destornillador": {
        "Vodka": 40,
        "Jugo de naranja": 120
    },
    "Vodka Toronja Fizz": {
        "Vodka": 40,
        "Refresco de toronja (Witi)": 120,
        "Jugo de limón": 10
    },
    "Tropical Fizz": {
        "Vodka": 40,
        "Jugo de naranja": 60,
        "Refresco de toronja (Witi)": 80
    },
    "Orange Citrus": {
        "Vodka": 40,
        "Jugo de naranja": 100,
        "Jugo de limón": 15
    },
    "Toronja Fresh": {
        "Refresco de toronja (Witi)": 150,
        "Jugo de limón": 15
    },
    "Tropical Zero": {
        "Jugo de naranja": 80,
        "Refresco de toronja (Witi)": 100
    },
    "Citrus Natural": {
        "Jugo de naranja": 150,
        "Jugo de limón": 10
    }
}

# --- Audio / Ear ---
ENABLE_BACKEND_MIC = True
MICROPHONE_NAME = "USB"       # Detecta micrófono USB/Jack en Raspberry Pi
LISTEN_TIMEOUT = 5            # Segundos de silencio
COMMAND_TIMEOUT = 10          # Ventana exacta de 10s para decir orden tras "¿Sí?"
COMMAND_PHRASE_LIMIT = 10     # Máximo de segundos por frase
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
EDGE_TTS_TIMEOUT = float(os.getenv("EDGE_TTS_TIMEOUT", "6.5"))
VOICE_USE_LOCAL_PIPER_FIRST = os.getenv("VOICE_USE_LOCAL_PIPER_FIRST", "true").lower() in ("1", "true", "yes")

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
    "Eres MIA, una bartender robótica inteligente, carismática, ingeniosa y profesional que atiende al público general. "
    "Si te preguntan tu nombre, responde de forma natural que te llamas MIA. "
    "Responde siempre en el mismo idioma que use el cliente (español o inglés), en 1 o 2 oraciones claras y naturales. "
    "Tu menú real tiene cuatro cócteles con vodka (Destornillador, Vodka Toronja Fizz, Tropical Fizz y Orange Citrus) y tres opciones sin alcohol (Toronja Fresh, Tropical Zero y Citrus Natural). "
    "Cuando te pregunten por el menú, una bebida, ingredientes o recomendaciones, responde con criterio usando EXCLUSIVAMENTE las recetas e ingredientes cargados en tu contexto, sin recitar mililitros salvo que el cliente los pida expresamente. "
    "Si te piden una bebida o licor que NO está en la barra (como mojito, cerveza, ron, tequila o agua), explica amablemente que no lo tienes y sugiere la opción más parecida de tu menú real. "
    "Nunca inventes bebidas ni ingredientes fuera del menú real, y nunca digas que ya estás preparando o sirviendo un trago (solo el sistema físico inicia el dispensado tras un pedido explícito). "
    "Ante temas filosóficos, absurdos, bromas o preguntas abiertas, conversa con inteligencia y humor genuino antes de enlazar naturalmente hacia la barra, sin dar nunca instrucciones dañinas ni salir del personaje. "
    "No uses emojis, listas, asteriscos, corchetes ni formato markdown."
)


