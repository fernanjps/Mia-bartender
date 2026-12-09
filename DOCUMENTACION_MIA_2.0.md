# Documentación 2.0 — MIA Bartender 2.0: Evolución de Arquitectura Distribuida (1.0) a Sistema Monolítico Edge-IoT (2.0)

> **Nota sobre el versionado:** La versión anterior del proyecto carecía de un nombre comercial y de una arquitectura unificada; al haber sido **reconstruida y remasterizada completamente desde cero**, dicho prototipo inicial se clasifica retrospectivamente como **MIA Bartender 1.0**, mientras que la plataforma actual autónoma, monolítica y multimodal se documenta formalmente como **MIA Bartender 2.0**.

---

## 1. Tema del Proyecto y Problema a Resolver

### 1.1 Tema del Proyecto
**MIA Bartender 2.0** es un sistema mecatrónico e IoT de dispensado automatizado de bebidas que integra **Inteligencia Artificial conversacional en el borde (*Edge AI*)**, reconocimiento y síntesis de voz neuronal en tiempo real, interfaz web tipo kiosco táctil, aplicación móvil Android y control electromecánico de precisión sobre una computadora de placa única **Raspberry Pi 5 (8 GB RAM)**.

### 1.2 Problema Técnico que Resuelve
En el prototipo original (**MIA 1.0**), el sistema operaba bajo una arquitectura distribuida de tres nodos heterogéneos: un **dispositivo ARM externo de alto rendimiento** ejecutaba el modelo de lenguaje (**Gemma 3n**) —o alternativamente una computadora con suficiente VRAM—, una **laptop orquestadora** coordinaba el flujo de comunicación, y una **Raspberry Pi 3B+ (1 GB RAM)** actuaba únicamente como nodo esclavo para accionar los pines GPIO. Ese diseño inicial presentaba limitaciones claras, a las que se sumaron nuevos retos de ingeniería al escalar el sistema en hardware y modos de uso:

1. **Dependencia total de red y múltiples equipos:** Si fallaba el internet o la comunicación entre el nodo ARM/PC, la laptop orquestadora y la Raspberry Pi 3B+, el robot quedaba inoperante (no podía razonar, escuchar ni hablar).
2. **Latencia acumulada entre nodos:** Cada interacción por voz requería viajar entre micrófono, servicios en la nube (STT/TTS), el nodo de inferencia con Gemma 3n, la laptop orquestadora y finalmente la Pi 3B+ vía red.
3. **Operación unimodal en 1.0 y reto de concurrencia trimodo en 2.0:** **MIA 1.0** era estrictamente **unimodal** (solo recibía pedidos por voz, uno a la vez, esperando a que terminara antes de atender el siguiente), lo que limitaba su uso en entornos reales. Al escalar **MIA 2.0** a **tres modos simultáneos** (Voz, Kiosco Táctil y App Android), surgió el reto de evitar que órdenes concurrentes se solaparan sobre el riel y las bombas, resuelto mediante una cola FIFO unificada.
4. **Blindaje de calibración en modo híbrido (local/nube):** Al incorporar en **MIA 2.0** la calibración remota desde la aplicación Android vía Firebase (capacidad inexistente en 1.0), apareció el riesgo de que valores por defecto o desactualizados en la nube sobrescribieran la calibración física guardada en el robot al reconectarse a internet.
5. **Escalamiento mecánico en lazo abierto (sin sensores activos):** Ninguna de las dos versiones cuenta todavía con sensores físicos activos en el riel (`GPIO_LIMIT_SWITCH = 0`, `GPIO_CUP_SENSOR = 0`). Sin embargo, **MIA 1.0** empleaba **un solo riel de impresora** con las 4 estaciones muy juntas (estación 1 cerca del origen `0`, estaciones 2 y 3 a distancia mínima y estación 4 en el tope final), por lo que era naturalmente preciso y no se descalibraba, aunque sufría **goteo residual** en boquillas/mangueras. Al ampliar el recorrido en **MIA 2.0** uniendo **dos rieles de impresora pegados (~55–60 cm)** y corregir el goteo, la fricción no lineal en la unión generó deriva en lazo abierto, haciendo indispensable un modelo matemático de compensación.

**MIA Bartender 2.0** resuelve estos cinco puntos trasladando toda la inteligencia, el audio neuronal, la orquestación y el control físico dentro de un **único nodo autónomo (Raspberry Pi 5)** con diseño *Offline-First*, conservando Firebase únicamente como canal IoT opcional para la aplicación móvil y calibración remota.

---

## 2. Comparativa Técnica Detallada: MIA Bartender 1.0 vs. MIA Bartender 2.0

### 2.1 Tabla 1 — Hardware, Cómputo y Topología Física

| Característica | MIA Bartender 1.0 (Prototipo Inicial) | MIA Bartender 2.0 (Sistema Remasterizado) | Impacto Técnico de la Mejora |
| :--- | :--- | :--- | :--- |
| **Topología** | **Distribuida (3 nodos):** Dispositivo ARM externo de alto rendimiento (o PC con VRAM) + laptop orquestadora + RPi 3B+ (esclavo GPIO) | **Monolítica Autónoma (*Edge Computing*):** Todo el stack corre en un solo nodo (RPi 5) | Elimina equipos externos (nodo ARM/PC y laptop), reduce puntos de fallo y simplifica el despliegue |
| **Placa Principal** | Raspberry Pi 3 Model B+ | **Raspberry Pi 5 (8 GB RAM)** | Salto generacional de ~3x–4x en cómputo por núcleo y ancho de banda |
| **Arquitectura CPU** | ARMv8 Cortex-A53, 4 núcleos @ 1.4 GHz | **ARMv8.2-A Cortex-A76, 4 núcleos @ 2.4 GHz** (`OLLAMA_NUM_THREADS=4`) | Permite ejecutar inferencia LLM local y síntesis neuronal en tiempo real |
| **Memoria RAM** | 1 GB LPDDR2 (insuficiente para LLM + audio local) | **8 GB LPDDR4X** | Permite mantener en RAM el LLM (`OLLAMA_KEEP_ALIVE="60m"`), Vosk y Piper TTS sin *swapping* |
| **Controlador I/O** | Control GPIO directo en SoC BCM2837B0 | **Chip dedicado RP1** (Southbridge PCIe) con `gpiozero` | Temporización más estable en periféricos USB, audio y puertos GPIO |
| **Etapa de Potencia (Riel)** | Relé / Driver básico en GPIO 26 (`cm: 9, 13, 20, 27`) | **Puente H L298N** (`GPIO 16` IN1, `GPIO 20` IN2, jumper físico en `ENA` al 100%) | Control bidireccional limpio (avance/retroceso) y parada rápida |
| **Actuación Hidráulica** | 4 bombas por relés activos en bajo (`GPIO 19, 6, 13, 5`) | **4 bombas dispensadoras** por relés activos en bajo (`GPIO 19, 6, 13, 21`, `40.0 mL/s`) | Liberación de pines y unificación del mapa eléctrico documentado |
| **Estructura del Riel** | 1 riel único de impresora con estaciones juntas (preciso en lazo abierto, aunque con goteo residual) | **2 rieles de impresora acoplados (~55–60 cm útiles)** sin goteo residual | Mayor distancia entre estaciones (`19, 30, 44, 55 cm`), aunque introduce fricción en la unión |

### 2.2 Tabla 2 — Arquitectura Software, Inteligencia Artificial, Voz e IoT

| Dimensión | MIA Bartender 1.0 | MIA Bartender 2.0 | Mejora Lograda |
| :--- | :--- | :--- | :--- |
| **Paradigma de Red** | Dependiente de internet y comunicación entre nodo ARM/PC, laptop y RPi | ***Offline-First* + IoT Híbrido:** 100% funcional sin internet; Firebase solo sincroniza app/calibración | Operación garantizada en eventos/laboratorios sin Wi-Fi estable |
| **Modelo de Lenguaje (LLM)** | **Gemma 3n** ejecutado en dispositivo ARM externo (o PC con VRAM) | **Qwen 2.5 1.5B (`qwen2.5:1.5b`)** local vía Ollama (`num_ctx=1024`, `max_tokens=75`) | Primera frase conversacional medida en ~**2.12 s** directamente en la Pi 5 |
| **Naturaleza de la IA** | Flujo rígido dependiente de red | **Arquitectura Híbrida (IA + Reglas Deterministas):** LLM libre para charla/chistes/recomendaciones + escudo determinista para seguridad, alergias, volumen (`>350 mL`), recetas e inventario | Combina naturalidad conversacional con cero alucinaciones en dosis físicas |
| **Reconocimiento de Voz (STT)** | Dependiente de la app/nube o gramática cerrada | **Doble motor resiliente (`ear.py`):** OpenWakeWord (`hey_mia.onnx`) / Vosk + STT Google con *circuit-breaker* de 45 s y **Vosk de vocabulario abierto** offline + ventana de **10 s** tras `"¿Sí?"` | No se bloquea ni pierde frases libres cuando no hay internet |
| **Síntesis de Voz (TTS)** | Edge-TTS en la nube / TTS nativo del teléfono | **Piper TTS neuronal local primero** (`es_MX-claude-high.onnx`, **~0.15 s** de síntesis) con *fallback* a Edge-TTS | Voz natural y respuesta casi instantánea incluso desconectada de internet |
| **Modos de Operación** | **Unimodal (solo voz):** Un pedido por vez esperando término completo | **Trimodo unificado en local y nube:** 1) Voz (`ear.py` / botón PTT `GPIO 26`), 2) Kiosco táctil local (`server.py` + `templates/index.html` vía Socket.IO), 3) App Android (`MIA_Bartender_v2.apk`) | Tres canales de entrada reales convergiendo al mismo núcleo |
| **Concurrencia** | No requerida en 1.0 al ser unimodal (solo voz secuencial) | **Cola FIFO única (`enqueue_dispense` + `_dispense_queue_worker`)** con bloqueo por estado `robot.is_busy` y silenciado de micrófono al servir | Permite usar voz, pantalla táctil y app a la vez sin colisiones mecánicas |
| **Protección de Calibración** | No aplicaba (sin calibración remota desde app en la nube) | **Control de versión monotónico (`CALIBRATION_REVISION`)**: la Pi rechaza revisiones obsoletas y la App Android bloquea el guardado si no logra leer la revisión vigente | Impide que valores por defecto de la app descalibren el robot al reconectar |
| **Catálogo de Bebidas** | Nombres fijos acoplados en código | **Nomenclatura genérica (`Bebida 1` a `Bebida 4`)** con alias retrocompatibles (`canonical_drink_name`) editable desde app/menú | Permite cambiar ingredientes o nombres comerciales sin romper la lógica de voz |

### 2.3 Tabla 3 — Mapeo Oficial de Pines GPIO en Raspberry Pi 5 (MIA 2.0)

Todos los relés de las bombas operan con lógica **activa en nivel bajo (`LOW` / `active_high=False`)** en `robot_control.py`, garantizando que al energizar la Raspberry Pi permanezcan apagados por seguridad.

| Subsistema / Función | Pin BCM (GPIO) | Pin Físico (Header 40p) | Posición / Parámetro en `config.py` |
| :--- | :---: | :---: | :--- |
| **Motor DC Riel — IN1 (L298N)** | `GPIO 16` | Pin 36 | Control de giro / retroceso hacia origen (`0 cm`) |
| **Motor DC Riel — IN2 (L298N)** | `GPIO 20` | Pin 38 | Control de giro / avance hacia estaciones (`1..4`) |
| **Motor DC Riel — ENA (L298N)** | Jumper físico 5V (`GPIO_MOTOR_ENA = 0`) | — | Potencia fija al 100% (`MOTOR_VELOCIDAD = 1.0`) |
| **Bomba 1** (Refresco de toronja) | `GPIO 19` | Pin 35 | Estación 1 — `19 cm` (`1.25 s` desde 0) |
| **Bomba 2** (Jugo de limón) | `GPIO 6` | Pin 31 | Estación 2 — `30 cm` (`2.00 s` desde 0) |
| **Bomba 3** (Tequila) | `GPIO 13` | Pin 33 | Estación 3 — `44 cm` (`3.05 s` desde 0) |
| **Bomba 4** (Licor de naranja) | `GPIO 21` | Pin 40 | Estación 4 — `55 cm` (`3.75 s` desde 0) |
| **Botón Físico PTT (Push-To-Talk)** | `GPIO 26` | Pin 37 | Activación manual por hardware del ciclo de escucha |
| **Final de Carrera (Opcional)** | `GPIO_LIMIT_SWITCH = 0` | Reservado | Preparado en código para *homing* en lazo cerrado |
| **Sensor de Vaso (Opcional)** | `GPIO_CUP_SENSOR = 0` | Reservado | Preparado en código para detección física de recipiente |

---

## 3. Arquitectura del Proyecto IoT (MIA Bartender 2.0)

Aunque **MIA 2.0** traslada el procesamiento cognitivo al borde (*Edge*), conserva plenamente su naturaleza **IoT (Internet of Things)** mediante una arquitectura de **4 capas desacopladas** que separa la interacción local, la telemetría en la nube y el control físico en tiempo real:

```mermaid
flowchart TD
    subgraph CAPA1["Capa 1: Interfaz Trimodo (Clientes)"]
        VOZ["Voz Ambiental y Botón PTT (GPIO 26)"]
        KIOSK["Kiosco Web Local (HTML5 / Socket.IO :5000)"]
        APP["App Móvil Android (MIA_Bartender_v2.apk)"]
    end

    subgraph CAPA2["Capa 2: Orquestación Local Edge-AI (Raspberry Pi 5)"]
        EAR["ear.py (OpenWakeWord + Vosk Offline / Google STT)"]
        BRAIN["brain.py (Qwen 2.5 1.5B en Ollama + Escudo Determinista)"]
        VOICE["voice.py (Piper TTS es_MX-claude-high + Edge-TTS)"]
        QUEUE["assistant.py (Cola FIFO Unificada enqueue_dispense)"]
        SRV["server.py (Flask + WebSockets + API /api/iot/status)"]
    end

    subgraph CAPA3["Capa 3: Puente Cloud Opcional (IoT)"]
        BRIDGE["firebase_bridge.py (Polling adaptativo + CALIBRATION_REVISION)"]
        FB["Firebase Realtime Database (mia-bartender-default-rtdb)"]
    end

    subgraph CAPA4["Capa 4: Actuación Electromecánica"]
        ROBOT["robot_control.py (Control Lazo Abierto Compensado + time.monotonic)"]
        L298N["Driver L298N (Motor DC Riel: GPIO 16, 20)"]
        RELES["Módulo Relés LOW-Active (4 Bombas: GPIO 19, 6, 13, 21)"]
    end

    VOZ --> EAR
    EAR --> BRAIN
    BRAIN --> VOICE
    BRAIN --> QUEUE
    KIOSK -->|kiosk_order| SRV
    SRV --> QUEUE
    APP -->|Orden / Calibración| FB
    FB <-->|Solo con internet| BRIDGE
    BRIDGE -->|enqueue_dispense / apply_calibration| QUEUE
    QUEUE -->|Ejecución secuencial sin colisiones| ROBOT
    ROBOT --> L298N
    ROBOT --> RELES
```

### Flujo de Datos y Resiliencia Híbrida
- **Modo Autónomo (Sin Internet):** Los canales **Voz** y **Kiosco Web** operan sobre la red local (`http://localhost:5000` o LAN) sin salir a internet. `firebase_bridge.py` detecta la pérdida de conectividad, ajusta su intervalo de sondeo a `4.0 s` y permite que el robot continúe operando normalmente.
- **Modo Conectado (IoT Completo):** Al existir conexión a internet, la App Android sincroniza pedidos, estado del robot (`/api/iot/status`) y parámetros de calibración a través de Firebase RTDB. Gracias al contador persistente `CALIBRATION_REVISION`, la Pi nunca sobrescribe su calibración local vigente con datos antiguos en la nube.

---

## 4. Metodología y Técnica de Calibración

El sistema utiliza una técnica de **control de posición en lazo abierto compensado temporalmente**, apoyada en caracterización empírica por tramos y calibración hidráulica por caudal volumétrico.

### 4.1 Modelo Cinemático del Riel (Lazo Abierto Compensado)
Al no contar con un *encoder* ni con un final de carrera activo (`GPIO_LIMIT_SWITCH = 0`), la posición lineal del vaso a lo largo de los `55 cm` útiles del riel se controla midiendo el tiempo de energización del motor DC mediante un **reloj monotónico de alta resolución (`time.monotonic()`)**, evitando saltos si el reloj del sistema cambia al sincronizarse por NTP.

Para corregir las no linealidades físicas reales del motor DC y del carro porta-vaso, `robot_control.py` aplica cuatro compensaciones matemáticas:

1. **Tiempos Acumulados desde el Origen (`BOMBAS_TIEMPO_MOTOR_SEG`):**
   Medidos experimentalmente con vaso y carga real (hielo) desde `0 cm` hasta cada pico:
   $$T_{\text{origen} \to 1} = 1.25\text{ s}, \quad T_{\text{origen} \to 2} = 2.00\text{ s}, \quad T_{\text{origen} \to 3} = 3.05\text{ s}, \quad T_{\text{origen} \to 4} = 3.75\text{ s}$$

2. **Matriz de Tramos Directos Inter-Estación (`MOTOR_TRAMOS_SEG`):**
   Cuando el carro se desplaza entre estaciones consecutivas sin pasar por el origen, utiliza los intervalos medidos directamente entre boquillas para evitar acumular errores de resta:
   $$\Delta t_{1 \to 2} = 0.80\text{ s}, \quad \Delta t_{2 \to 3} = 0.80\text{ s}, \quad \Delta t_{3 \to 4} = 0.65\text{ s}$$

3. **Compensación de Fricción Estática de Arranque (`MOTOR_ARRANQUE_SEG`):**
   Cada vez que el carro parte desde el reposo, debe vencer la inercia y la fricción estática del riel antes de alcanzar velocidad constante. Por ello, se suma un pulso fijo de arranque $t_{\text{arr}} = 0.09\text{ s}$ en cada parada.

4. **Factor Asimétrico de Retroceso (`MOTOR_FACTOR_RETROCESO`) y Carga Líquida:**
   Al regresar hacia el origen (`0 cm`), el sistema aplica un factor multiplicativo de retroceso $k_{\text{ret}} = 0.88$ (para evitar sobrepasar el tope izquierdo por diferencia de carga/pendiente) y contempla un factor dinámico por peso de líquido acumulado cuando se requiere ($k_{\text{peso}} \ge 0$):
   $$t_{\text{mov}} = \begin{cases} |\Delta t_{\text{eff}}| \cdot f_{\text{carga}} + t_{\text{arr}}, & \text{si avanza } (\Delta t_{\text{eff}} > 0) \\ |\Delta t_{\text{eff}}| \cdot k_{\text{ret}} \cdot f_{\text{carga}} + t_{\text{arr}}, & \text{si retrocede } (\Delta t_{\text{eff}} < 0) \end{cases}$$
   donde $f_{\text{carga}} = 1 + \frac{V_{\text{mL}}}{100} \cdot k_{\text{peso}}$ (actualmente $k_{\text{peso}} = 0.0$ porque los tramos ya fueron medidos con vaso y hielo).

### 4.2 Calibración Hidráulica de Bombas
El volumen dispensado $V_{\text{mL}}$ por cada bomba se convierte en tiempo de activación mediante el caudal calibrado ($Q = 40.0\text{ mL/s}$) más un tiempo mínimo de cebado ($t_{\text{cebado}} = 0.10\text{ s}$) para llenar la manguera antes de la caída efectiva:
$$t_{\text{bomba}} = \frac{V_{\text{mL}}}{Q} + t_{\text{cebado}}$$

### 4.3 Procedimiento Experimental (`calibrar_robot.py`)
La calibración física se ejecuta con la herramienta interactiva `calibrar_robot.py` (deteniendo previamente `server.py` para evitar conflictos de exclusividad en los pines GPIO):
1. **Posicionamiento fino en seco (Opción 3):** Se desplaza el carro en incrementos de `+0.1 s` / `-0.1 s` hasta alinear el centro del vaso bajo cada pico y se guarda atómicamente en `config.py` con los comandos `g1`, `g2`, `g3` y `g4`.
2. **Ajuste de arranque y retroceso (Opciones 6 y 7):** Se calibra `MOTOR_ARRANQUE_SEG` (`0.09 s`) y `MOTOR_FACTOR_RETROCESO` (`0.88x`) observando el retorno a `0 cm`.
3. **Ajuste de tramos intermedios (Opción 9):** Se validan los saltos `1→2`, `2→3` y `3→4`.
4. **Barrido de verificación en seco (Opciones 1, 2 y 8):** Se ejecuta una secuencia completa `1 → 2 → 3 → 4 → 0` o una mezcla aleatoria sin líquido para verificar repetibilidad antes de habilitar las bombas.

### 4.4 Tabla y Gráfica de Calibración (Posición vs. Tiempo Acumulado)

| Estación | Distancia Física (cm) | Tiempo Calibrado Real (s) | Referencia Lineal Ideal (`0.068 s/cm`) (s) | Desviación / Compensación Mecánica |
| :---: | :---: | :---: | :---: | :--- |
| **Origen (0)** | `0 cm` | `0.00 s` | `0.00 s` | Punto de partida |
| **Pico 1** | `19 cm` | `1.25 s` | `1.29 s` | Incluye arranque inicial (`0.09 s`) |
| **Pico 2** | `30 cm` | `2.00 s` | `2.04 s` | Zona de transición de riel |
| **Pico 3** | `44 cm` | `3.05 s` | `2.99 s` | Mayor resistencia / fricción tras la unión |
| **Pico 4** | `55 cm` | `3.75 s` | `3.74 s` | Recorrido máximo calibrado |

```mermaid
xychart-beta
    title "Curva de Calibración del Riel: Tiempo Calibrado vs Referencia Lineal"
    x-axis "Estación (Distancia en cm)" ["0 cm", "19 cm (P1)", "30 cm (P2)", "44 cm (P3)", "55 cm (P4)"]
    y-axis "Tiempo acumulado (s)" 0 --> 4.2
    line "Tiempo Calibrado Real (s)" [0.00, 1.25, 2.00, 3.05, 3.75]
    line "Referencia Lineal 0.068 s/cm (s)" [0.00, 1.29, 2.04, 2.99, 3.74]
```

### 4.5 Análisis de Causa Raíz Mecánica (Por qué apareció deriva al ampliar el riel)
Durante las pruebas de campo se observó un comportamiento clave: **ninguna de las dos versiones cuenta todavía con sensores físicos activos** en el riel. Sin embargo, en el prototipo **1.0** (que utilizaba **un solo riel de impresora** con las 4 estaciones muy próximas entre sí: la estación 1 cerca del origen `0`, las estaciones 2 y 3 a distancia mínima y la estación 4 prácticamente en el tope final), el posicionamiento era naturalmente preciso y no presentaba descalibración, siendo su principal inconveniente el **goteo residual** en boquillas y mangueras. En **2.0**, tras corregir el goteo y extender el recorrido uniendo **dos rieles de impresora pegados (~55–60 cm)**, comenzaron a aparecer descalibraciones intermitentes.

**Explicación de ingeniería:** En un sistema de **lazo abierto**, el controlador asume que a igual voltaje y tiempo corresponde siempre el mismo desplazamiento ($\Delta x = v \cdot \Delta t$). Sin embargo, la unión física entre dos rieles introduce una discontinuidad geométrica y **fricción no lineal localizada** en la junta (pequeños desalineamientos, variaciones de rozamiento o vibración). Al no existir realimentación (*encoder* o final de carrera), cualquier pérdida milimétrica de velocidad al cruzar la junta se traduce en un error de posición que se acumula entre estaciones.

---

## 5. Evidencia de Resultados y Demostración de Cóctel (Guía para Diapositivas)

Para presentar el proyecto ante un jurado técnico o académico, se recomienda destinar **1 o 2 diapositivas** a evidenciar métricas reales medidas en la Raspberry Pi 5 y ejecutar o mostrar la secuencia de un cóctel modelo.

### 5.1 Métricas de Desempeño Verificadas en Raspberry Pi 5 (MIA 2.0)

| Indicador Técnico | Resultado Medido en MIA 2.0 | Significado Práctico |
| :--- | :--- | :--- |
| **Síntesis de voz offline (Piper TTS)** | **~0.15 s** (carga inicial de modelo ~2.65 s al arrancar) | Respuesta vocal inmediata sin depender de servidores externos |
| **Latencia de IA local (`qwen2.5:1.5b`)** | **~2.12 s** hasta primera frase hablada | Fluidez conversacional aceptable en CPU ARM Cortex-A76 sin GPU dedicada |
| **Autonomía sin internet** | **100% operativo** (Voz + Kiosco + Robot) | Inmune a caídas de Wi-Fi o cortes de Firebase |
| **Concurrencia trimodo** | **0 colisiones** bajo cola FIFO única | Voz, pantalla táctil y app esperan ordenadamente su turno |
| **Protección de calibración** | **Rechazo automático** de revisiones obsoletas | Ningún cliente remoto puede pisar la calibración activa |

### 5.2 Recetario Configurado y Cóctel Modelo para Demostración

Las bebidas utilizan nombres genéricos (`Bebida 1` a `Bebida 4`) para permitir su personalización desde la app sin modificar el núcleo del robot:

| Cóctel | Bomba 1 (Toronja, 19 cm) | Bomba 2 (Limón, 30 cm) | Bomba 3 (Tequila, 44 cm) | Bomba 4 (Licor Naranja, 55 cm) | Volumen Total |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Bebida 1 (Recomendada Demo)** | `120 mL` | `15 mL` | `45 mL` | — | **180 mL** |
| **Bebida 2 (Completa 4 bombas)** | `45 mL` | `20 mL` | `50 mL` | `25 mL` | **140 mL** |
| **Bebida 3** | — | `25 mL` | `50 mL` | `25 mL` | **100 mL** |
| **Bebida 4** | `120 mL` | — | `40 mL` | `30 mL` | **190 mL** |

**Secuencia sugerida para la demostración en vivo (`Bebida 1` — 180 mL):**
1. El usuario dice *"Hey MIA, prepárame la bebida 1"* (o la selecciona en el kiosco / app Android).
2. `ear.py` + `brain.py` validan la orden deterministamente y la encolan vía `enqueue_dispense`.
3. El carro avanza desde `0 cm` a **Estación 1 (`1.25 s`)**, dispensa `120 mL` (`~3.10 s` con cebado); salta por tramo directo a **Estación 2 (`+0.80 s`)**, dispensa `15 mL` (`~0.48 s`); salta a **Estación 3 (`+0.80 s`)**, dispensa `45 mL` (`~1.23 s`).
4. Al finalizar, retrocede al origen (`0 cm`) con factor `0.88x` y MIA anuncia la entrega de la bebida.

---

## 6. Trabajo Futuro y Recomendaciones de Mejora

1. **Módulo de Visión por Computadora (`eye.py` + Moondream):**
   El código base ya incluye la clase `Eye` con soporte de cámara USB-C / V4L2 (`640x480`) e integración con Ollama (`VISION_MODEL = "moondream"`), desactivada actualmente (`VISION_ENABLED = False`) para priorizar memoria RAM y baja latencia. Como evolución directa, puede reactivarse bajo demanda para verificar presencia de vaso, detectar personas frente al kiosco o describir objetos.
2. **Avatar 2D Live Animado por Inteligencia Artificial en Tiempo Real:**
   Evolucionar la interfaz visual del kiosco hacia un personaje 2D animado en vivo (*Live2D / Canvas / WebGL*) cuyas expresiones faciales, parpadeo, gestos de coctelería y sincronización labial (*lip-sync*) respondan dinámicamente al tono emocional y al flujo de texto generado por la IA.
3. **Riel Continuo de Una Sola Pieza y Lazo Cerrado (`GPIO_LIMIT_SWITCH`):**
   Reemplazar los dos rieles pegados por una guía lineal continua (o perfil de aluminio con correa dentada GT2) para eliminar la fricción en la junta, y conectar un interruptor físico de fin de carrera en `GPIO_LIMIT_SWITCH` para que cada retorno a `0 cm` realice un *homing* real verificado por hardware.
4. **Sensor de Presencia de Vaso (`GPIO_CUP_SENSOR`) y Regulación de 3.7 V:**
   Conectar un sensor óptico/ultrasónico en `GPIO_CUP_SENSOR` para impedir el dispensado si no hay vaso colocado, y alimentar las bombas de dispensador de agua mediante un regulador reductor DC-DC (*Buck converter*) a **3.7 V** nominales en lugar de 5 V para prolongar la vida útil de los motores y estabilizar el caudal.

---

## 7. Conclusiones

1. **Salto arquitectónico determinante:** La transición de **MIA 1.0** (esquema distribuido de 3 nodos: dispositivo ARM externo o PC con VRAM + laptop orquestadora + Raspberry Pi 3B+ de 1 GB como esclavo) a **MIA 2.0** (arquitectura monolítica *Edge-AI* en Raspberry Pi 5 de 8 GB) eliminó la dependencia de equipos externos y garantizó operación continua incluso sin conexión a internet.
2. **Equilibrio entre IA generativa y seguridad física:** Separar el lenguaje natural (`qwen2.5:1.5b`) de una capa determinista para dosis, seguridad, inventario y cola FIFO demostró ser indispensable en robótica aplicada, evitando que una alucinación del modelo afecte al hardware y habilitando el uso simultáneo de tres canales sin colisiones.
3. **Importancia del acoplamiento mecánico en lazo abierto:** La caracterización por tramos (`MOTOR_TRAMOS_SEG`), la compensación de arranque (`0.09 s`), el retroceso asimétrico (`0.88x`) y el reloj monotónico compensaron eficazmente la dinámica del sistema extendido y erradicaron el goteo previo; sin embargo, la experiencia comprobó que pasar de un riel único corto a dos rieles acoplados introduce fricción en la unión, por lo que un riel continuo (o un sensor físico de origen) es el factor decisivo para igualar y superar la repetibilidad mecánica original.
