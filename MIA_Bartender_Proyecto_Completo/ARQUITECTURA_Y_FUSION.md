# 🍹 MIA Bartender - Arquitectura Distribuida y Guía de Fusión

Sistema robótico coctelero IoT con control distribuido en tiempo real, síntesis de voz, reconocimiento de lenguaje natural, quiosco interactivo con avatar lip-sync y panel de administración en la nube.

---

## 🏗️ 1. Arquitectura del Sistema

```mermaid
graph TD
    subgraph Clientes ["📱 Clientes de Usuario & Operación"]
        A["App Móvil Android (Kotlin)<br/>• Wake-Word 'Mía'<br/>• TTS Nativo<br/>• Anti-Eco 4 Capas"]
        B["Kiosk Web TV (HTML5/JS)<br/>• Avatar Lip-Sync Visemas<br/>• Menú Dinámico RTDB"]
        C["Portal Admin / Calibrador<br/>• Banco de pruebas manual<br/>• Calibración mL/s y cm/s<br/>• Editor de Recetas"]
    end

    subgraph Firebase ["☁️ Nube de Google Firebase"]
        DB[("Firebase Realtime Database<br/>mia-bartender-default-rtdb")]
        HOST["Firebase Hosting<br/>mia-bartender.web.app"]
    end

    subgraph Hardware ["🤖 Hardware Físico (Raspberry Pi)"]
        IOT["dispenser_iot.py<br/>(Daemon systemd en segundo plano)"]
        ROBOT["robot_control.py<br/>(Controlador gpiozero)"]
        RELAYS["Módulo de 4 Relés (Bombas)<br/>• Bomba 1: Toronja (GPIO 19)<br/>• Bomba 2: Limón (GPIO 6)<br/>• Bomba 3: Tequila (GPIO 13)<br/>• Bomba 4: Naranja (GPIO 5)"]
        RAIL["Riel Motor de Vaso<br/>• GPIO 26 / Driver L298N"]
    end

    A -->|Escribe /dispenser/order| DB
    B -->|Escribe /dispenser/order| DB
    C -->|Escribe /dispenser/manual_test & /config| DB
    HOST -->|Sirve index.html & admin.html| B
    HOST -->|Sirve admin.html| C

    DB <-->|Lectura/Escritura bidireccional <50ms| IOT
    IOT --> ROBOT
    ROBOT --> RELAYS
    ROBOT --> RAIL
```

---

## 📌 2. Mapeo de Pines GPIO (Raspberry Pi 3 & 5)

Todos los relés están configurados como **activos en nivel bajo (`LOW` / `active_high=False`)**, garantizando que arranquen en estado apagado.

| Dispositivo / Función | Pin BCM (GPIO) | Pin Físico (Header) | Estado / Notas |
| :--- | :---: | :---: | :--- |
| **Bomba 1** (Refresco de toronja / Witi) | **GPIO 19** | **Pin 35** | Relé 1 - Calibrable en mL/s |
| **Bomba 2** (Jugo de limón fresco) | **GPIO 6** | **Pin 31** | Relé 2 - Calibrable en mL/s |
| **Bomba 3** (Tequila blanco) | **GPIO 13** | **Pin 33** | Relé 3 - Calibrable en mL/s |
| **Bomba 4** (Licor de naranja) | **GPIO 5** | **Pin 29** | Relé 4 - Calibrable en mL/s |
| **Riel de Movimiento del Vaso** | **GPIO 26** | **Pin 37** | Relé 5 / Driver - Calibrable en cm/s |
| **GND (Tierra)** | Ground | **Pin 39 / 30 / 25** | Tierra común para relés |
| **VCC (5V)** | 5V Power | **Pin 2 / 4** | Alimentación lógica de bobinas |

---

## 🚀 3. URLs en Vivo y Despliegue

- **Kiosk TV Principal (Display con Avatar):** [https://mia-bartender.web.app/](https://mia-bartender.web.app/)
- **Portal de Administración y Calibración:** [https://mia-bartender.web.app/admin.html](https://mia-bartender.web.app/admin.html)
- **Base de Datos en Tiempo Real:** `https://mia-bartender-default-rtdb.firebaseio.com/`

---

## ⚙️ 4. Guía de Fusión con Raspberry Pi 5

Para integrar con el código que ya tiene tu compañero en la Pi 5:

1. **Reemplazo o Integración de `dispenser_iot.py`:**
   Este archivo es el corazón del cliente IoT. Mantiene un hilo de latido (`heartbeat`) cada 6 segundos hacia Firebase y lee las órdenes y pruebas manuales con una sola llamada consolidada.
2. **Lógica de Calibración en `robot_control.py`:**
   El método `activar_bomba(pump_key, amount_ml)` calcula el tiempo de encendido exacto según el caudal calibrado en Firebase:
   $$\text{tiempo\_servido} = \frac{\text{amount\_ml}}{\text{flow\_rate}}$$
3. **Control del Riel:**
   El método `mover_motor(target_cm)` y la función `test_pump("rail_motor", duration)` permiten mover el vaso a las coordenadas físicas de cada bomba (`cm: 9, 13, 20, 27`).

---

## 📱 5. Aplicación Móvil Android

- **Ubicación:** `3_App_Movil_Android/`
- **APK compilado:** `3_App_Movil_Android/MIA_Bartender.apk`
- **Puntos clave de `MainActivity.kt`:**
  - **Reconocimiento continuo:** Inicia el reconocimiento de voz en modo bucle resiliente.
  - **Wake-Word estricto:** Exige la palabra `"Mía"` o verbos explícitos para despachar bebidas.
  - **Anti-Feedback acústico:**
    - `speechRecognizer?.cancel()` purga el búfer de audio en el milisegundo en que MIA habla.
    - Se deshabilitan eventos de voz durante la reproducción TTS.
    - Cooldown de 1.2 segundos después de que el audio termina para disipar cualquier reverberación acústica en la sala.
