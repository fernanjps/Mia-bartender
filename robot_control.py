"""
MIA - Control de Hardware Embebido (Raspberry Pi 5)
Control directo de Motor DC L298N (Riel) y Bombas Peristálticas mediante gpiozero.
Elimina completamente la arquitectura esclava HTTP y ejecuta secuencias de dispensado [DISPENSE: ...]
de forma nativa y segura en hilos.
"""

import os
import re
import json
import time
import threading
import unicodedata
from config import (
    GPIO_MOTOR_IN1, GPIO_MOTOR_IN2, GPIO_MOTOR_ENA,
    PUMPS_PINS, MOTOR_VELOCIDAD, SEGUNDOS_POR_CM, MOTOR_ARRANQUE_SEG,
    MOTOR_FACTOR_RETROCESO, MOTOR_COMPENSACION_PESO_POR_100ML, MOTOR_TRAMOS_SEG, MOTOR_HOMING_SEG,
    MOTOR_HOMING_SIEMPRE, BOMBAS_TIEMPO_MOTOR_SEG,
    BOMBAS_ML_POR_SEGUNDO, BOMBA_SEGUNDOS_CEBADO, BOMBAS_SEGUNDOS_OVERRIDE,
    DESCONTAR_INVENTARIO, BOMBAS_CONFIG, RECETAS_COCTELES, REQUIRE_CUP_SENSOR,
    GPIO_LIMIT_SWITCH, GPIO_CUP_SENSOR
)
try:
    from config import CALIBRATION_REVISION
except ImportError:
    CALIBRATION_REVISION = 1
try:
    from config import MOTOR_TOPE_EXTRA_SEG, MOTOR_DESPEGUE_TOPE_SEG, MOTOR_PRE_PEDIDO_TOPE_SEG
except ImportError:
    MOTOR_TOPE_EXTRA_SEG = 0.25
    MOTOR_DESPEGUE_TOPE_SEG = 0.10
    MOTOR_PRE_PEDIDO_TOPE_SEG = 2.20

# Intentar importar gpiozero (Bookworm / Raspberry Pi 5)
try:
    from gpiozero import OutputDevice, PWMOutputDevice, Button as GpioButton
    GPIOZERO_AVAILABLE = True
except (ImportError, Exception) as e:
    GPIOZERO_AVAILABLE = False
    GpioButton = None
    print(f"⚠️ [ROBOT] gpiozero no disponible en este entorno: {e}. Activando modo SIMULADO.")


class RobotControl:
    """Controlador físico directo del robot coctelero en Raspberry Pi 5."""

    def __init__(self):
        self.is_busy = False
        self.current_position = 0  # Posición del riel en cm
        self.current_time_sec = 0.0  # Posición acumulada del riel en segundos desde 0 cm
        self.current_station = 0  # 0=origen, 1..4=pico calibrado, None=posición libre
        self._needs_homing = True
        self._homed_at_launch = False
        # Compensadores desactivados en ejecución: se conservan atributos en 0.0/1.0 por compatibilidad con Admin/Firebase
        self.motor_arranque_seg = 0.0
        self.motor_factor_retroceso = 1.0
        self.motor_compensacion_peso_100ml = 0.0
        self.current_liquid_ml = 0.0
        self.motor_tramos_seg = dict(MOTOR_TRAMOS_SEG or {})
        self.bombas_tiempo_motor_seg = dict(BOMBAS_TIEMPO_MOTOR_SEG or {})
        self.bombas_ml_por_segundo = max(0.5, float(BOMBAS_ML_POR_SEGUNDO or 15.0))
        self.bomba_segundos_cebado = max(0.0, float(BOMBA_SEGUNDOS_CEBADO or 0.0))
        self.bombas_segundos_override = dict(BOMBAS_SEGUNDOS_OVERRIDE or {})
        self.calibration_revision = max(1, int(CALIBRATION_REVISION or 1))
        self.current_drink = None
        self.current_step_index = 0
        self.total_steps = 0
        self.current_step_info = ""
        self.cup_present = True    # Actualizado por ESP32 / Arduino (/api/iot/telemetry)
        self.last_sensor_distance_cm = None
        self._emergency_abort = False
        self.dry_run_mode = False
        self._lock = threading.Lock()
        self._inv_lock = threading.Lock()
        self.hardware_active = False

        self._in1 = None
        self._in2 = None
        self._ena = None
        self._limit_switch = None
        self._cup_sensor_gpio = None
        self.pumps = {}

        self._setup_hardware()

    def _setup_hardware(self):
        """Inicializa los pines GPIO usando gpiozero en Raspberry Pi 5."""
        if not GPIOZERO_AVAILABLE:
            print("🤖 [ROBOT] Inicializado en modo SIMULADO (Sin hardware GPIO físico).")
            return

        try:
            # Motor DC (L298N)
            self._in1 = OutputDevice(GPIO_MOTOR_IN1, initial_value=False)
            self._in2 = OutputDevice(GPIO_MOTOR_IN2, initial_value=False)
            if GPIO_MOTOR_ENA and GPIO_MOTOR_ENA > 0:
                self._ena = PWMOutputDevice(GPIO_MOTOR_ENA, initial_value=0, frequency=1000)
            else:
                self._ena = None
                print("⚙️ [ROBOT] ENA usa jumper físico de 5V en L298N (100% potencia fija).")

            # Bombas Peristálticas (Relés activos en bajo)
            # active_high=False e initial_value=False asegura que los relés arranquen en reposo (apagados)
            for pump_key, pin in PUMPS_PINS.items():
                self.pumps[pump_key] = OutputDevice(pin, active_high=False, initial_value=False)

            if GPIO_LIMIT_SWITCH > 0 and GpioButton is not None:
                self._limit_switch = GpioButton(GPIO_LIMIT_SWITCH, pull_up=True, bounce_time=0.02)
                print(f"🛑 [ROBOT] Final de carrera (Homing 0cm) activo en GPIO {GPIO_LIMIT_SWITCH}")
            if GPIO_CUP_SENSOR > 0 and GpioButton is not None:
                self._cup_sensor_gpio = GpioButton(GPIO_CUP_SENSOR, pull_up=True, bounce_time=0.05)
                print(f"🥛 [ROBOT] Sensor físico de vaso activo en GPIO {GPIO_CUP_SENSOR}")

            self.hardware_active = True
            print("🤖 [ROBOT] ✅ Hardware GPIO inicializado con éxito en Raspberry Pi 5 (gpiozero).")
        except Exception as e:
            self.hardware_active = False
            print(f"⚠️ [ROBOT] Error configurando pines GPIO con gpiozero: {e}. Modo SIMULADO activado.")

    def is_cup_detected(self) -> bool:
        """Verifica sensor físico local en GPIO o telemetría de ESP32/Arduino."""
        if self._cup_sensor_gpio is not None:
            self.cup_present = bool(self._cup_sensor_gpio.is_pressed)
        return bool(self.cup_present)

    def emergency_stop(self):
        """Parada de emergencia inmediata (corta motor y todas las bombas en <100ms)."""
        self._emergency_abort = True
        self._needs_homing = True
        self._homed_at_launch = False
        self.detener_motor()
        for pump_key, pump in self.pumps.items():
            try:
                pump.off()
            except Exception as e:
                print(f"❌ [ROBOT] Error apagando bomba {pump_key} en emergencia: {e}")
        print("🛑 [ROBOT] ¡PARADA DE EMERGENCIA ACTIVADA! Motor y bombas detenidos.")

    def _interruptible_sleep(self, duration):
        """Duerme usando reloj monotónico en intervalos de 5ms para máxima precisión en riel rápido."""
        end_time = time.monotonic() + max(0.0, duration)
        while True:
            remaining = end_time - time.monotonic()
            if remaining <= 0.0:
                break
            if self._emergency_abort:
                return False
            time.sleep(min(0.005, remaining))
        return not self._emergency_abort

    def deduct_inventory_ml(self, steps):
        """Descuenta atómicamente los mL servidos de inventario.json y deshabilita bombas agotadas."""
        inv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inventario.json")
        if not os.path.exists(inv_path) or not steps:
            return
        with self._inv_lock:
            try:
                with open(inv_path, "r", encoding="utf-8") as f:
                    inv = json.load(f)
                bombas = inv.get("bombas", {})
                changed = False
                for step in steps:
                    pkey = step.get("pump")
                    used_ml = int(step.get("amount_ml", 0))
                    if pkey in bombas and used_ml > 0:
                        rem = max(0, int(bombas[pkey].get("ml_restantes", 0)) - used_ml)
                        bombas[pkey]["ml_restantes"] = rem
                        if rem <= 0:
                            bombas[pkey]["disponible"] = False
                        changed = True
                if changed:
                    tmp_path = f"{inv_path}.tmp"
                    with open(tmp_path, "w", encoding="utf-8") as f:
                        json.dump(inv, f, ensure_ascii=False, indent=2)
                    os.replace(tmp_path, inv_path)
            except Exception as e:
                print(f"⚠️ [ROBOT] Error actualizando stock en inventario.json: {e}")

    def detener_motor(self):
        """Detiene el movimiento del motor del riel."""
        if self.hardware_active and self._in1 and self._in2:
            try:
                self._in1.off()
                self._in2.off()
                if self._ena is not None:
                    self._ena.value = 0
            except Exception as e:
                print(f"❌ [ROBOT] Error deteniendo motor: {e}")

    def _effective_travel_sec(self, logical_sec: float) -> float:
        """Devuelve segundos puros de recorrido (compensación de arranque comentada/desactivada)."""
        t = max(0.0, float(logical_sec))
        # t_arr = max(0.0, float(self.motor_arranque_seg or 0.0))
        # return max(0.0, t - t_arr)
        return t

    def homing_tope_y_despegue(self, left_sec=None):
        """Lleva el carro al tope físico izquierdo (0) y luego avanza 0.10s para fijar el punto de arranque exacto."""
        dur_left = max(0.05, float(MOTOR_PRE_PEDIDO_TOPE_SEG if left_sec is None else left_sec))
        dur_despegue = max(0.0, float(MOTOR_DESPEGUE_TOPE_SEG or 0.10))
        print(f"🏠 [ROBOT-TOPE] Asentando en tope izquierdo 0 ({dur_left:.2f}s) + despegue ({dur_despegue:.2f}s)...")
        if self.hardware_active and self._in1 and self._in2:
            try:
                self._in1.on()
                self._in2.off()
                if self._ena is not None:
                    self._ena.value = MOTOR_VELOCIDAD
                ok = self._interruptible_sleep(dur_left)
                self.detener_motor()
                if not ok or self._emergency_abort:
                    return False
                if dur_despegue > 0.0:
                    if not self._interruptible_sleep(0.15):
                        return False
                    self._in1.off()
                    self._in2.on()
                    if self._ena is not None:
                        self._ena.value = MOTOR_VELOCIDAD
                    ok2 = self._interruptible_sleep(dur_despegue)
                    self.detener_motor()
                    if not ok2 or self._emergency_abort:
                        return False
            except Exception as e:
                print(f"❌ [ROBOT-TOPE] Error asentando origen: {e}")
                self.detener_motor()
                return False
        else:
            self._interruptible_sleep(min(dur_left + dur_despegue, 0.3))

        if self._emergency_abort:
            return False
        self.current_position = 0
        self.current_time_sec = 0.0
        self.current_station = 0
        self._homed_at_launch = True
        self._needs_homing = False
        print(f"🏠 [ROBOT-TOPE] Carro listo en arranque 0.00s (tras tope + {dur_despegue:.2f}s).")
        return True

    def mover_izquierda_manual(self, seg):
        """Mueve manualmente el carro hacia la izquierda (hacia el tope 0) incluso si el contador marca 0.00s."""
        dur = max(0.05, min(abs(float(seg)), 4.0))
        print(f"⬅️ [ROBOT-MANUAL] Retroceso manual a la izquierda ({dur:.2f}s)...")
        if self.hardware_active and self._in1 and self._in2:
            try:
                self._in1.on()
                self._in2.off()
                if self._ena is not None:
                    self._ena.value = MOTOR_VELOCIDAD
                ok = self._interruptible_sleep(dur)
                self.detener_motor()
                if not ok:
                    return False
            except Exception as e:
                print(f"❌ [ROBOT-MANUAL] Error en retroceso manual: {e}")
                self.detener_motor()
                return False
        else:
            self._interruptible_sleep(min(dur, 0.3))
        self.current_time_sec = round(max(0.0, self.current_time_sec - dur), 2)
        if self.current_time_sec <= 0.0:
            self.current_position = 0
        self.current_station = None
        self._homed_at_launch = False
        return True

    def _resolve_station_id(self, target_cm, target_sec=None):
        """Identifica la estación (0 en origen, 1..4 en pico, None en posición libre)."""
        if target_cm == 0 or (target_sec is not None and float(target_sec) == 0.0):
            return 0
        for idx in range(1, 5):
            key = f"pump_{idx}"
            if target_cm == BOMBAS_CONFIG.get(key, {}).get("cm"):
                if target_sec is None or abs(float(target_sec) - float(self.bombas_tiempo_motor_seg.get(key, 0.0))) < 0.02:
                    return idx
        return None

    def _segment_travel_sec(self, from_station, to_station):
        """Devuelve el desplazamiento medido entre dos estaciones (1..4) respetando intacto el arranque de calibrar_robot.py."""
        tramos = getattr(self, "motor_tramos_seg", None) or {}
        if from_station in (1, 2, 3, 4) and to_station in (1, 2, 3, 4) and from_station != to_station:
            lo, hi = min(from_station, to_station), max(from_station, to_station)
            total = 0.0
            for k in range(lo, hi):
                val = float(tramos.get(f"{k}_{k + 1}", 0.0) or 0.0)
                if val <= 0.0:
                    return None
                total += val
            return total if to_station > from_station else -total
        return None

    def mover_motor(self, target_cm, target_sec=None):
        """Desplaza el carro respetando el arranque fijo y compensando peso acumulado hacia Bomba 3 y 4 (y regreso)."""
        t_arr = max(0.0, float(getattr(self, "motor_arranque_seg", 0.0) or 0.0))
        curr_station = getattr(self, "current_station", None)
        target_station = self._resolve_station_id(target_cm, target_sec)
        seg_delta = self._segment_travel_sec(curr_station, target_station)

        if seg_delta is not None:
            delta_eff = seg_delta
            target_t = (
                float((self.bombas_tiempo_motor_seg or {}).get(f"pump_{target_station}", 0.0) or 0.0)
                or max(0.0, self.current_time_sec + seg_delta)
            )
        elif target_sec is not None:
            target_t = max(0.0, float(target_sec))
            eff_curr = self._effective_travel_sec(self.current_time_sec)
            eff_target = self._effective_travel_sec(target_t)
            delta_eff = eff_target - eff_curr
            if abs(delta_eff) < 0.01:
                self.current_position = target_cm
                self.current_station = target_station
                if target_t == 0.0:
                    self.current_time_sec = 0.0
                return True
        else:
            if target_cm == self.current_position:
                return True
            eff_curr = self._effective_travel_sec(self.current_time_sec)
            eff_target = max(0.0, float(target_cm) * SEGUNDOS_POR_CM) if target_cm > 0 else 0.0
            delta_eff = eff_target - eff_curr
            if abs(delta_eff) < 0.01:
                self.current_position = target_cm
                self.current_station = target_station
                if target_cm == 0:
                    self.current_time_sec = 0.0
                return True
            target_t = eff_target if eff_target > 0.0 else 0.0

        # --- Compensadores anteriores comentados/desactivados (solo segundos puros) ---
        # t_arr = max(0.0, float(getattr(self, "motor_arranque_seg", 0.0) or 0.0))
        # factor_ret = max(0.5, min(1.5, float(getattr(self, "motor_factor_retroceso", 1.0) or 1.0)))
        # liquid_ml = max(0.0, float(getattr(self, "current_liquid_ml", 0.0) or 0.0))
        # peso_k = max(0.0, min(0.4, float(getattr(self, "motor_compensacion_peso_100ml", 0.0) or 0.0)))
        # if liquid_ml > 0.0 and (target_station in (3, 4) or delta_eff < 0):
        #     load_factor = 1.0 + (liquid_ml / 100.0) * peso_k
        # else:
        #     load_factor = 1.0
        # travel_time = abs(delta_eff) * factor_ret * load_factor if delta_eff < 0 else abs(delta_eff) * load_factor
        # tiempo_movimiento = travel_time + t_arr

        is_return_zero = (target_cm == 0 or (target_sec is not None and float(target_sec) == 0.0))
        extra_tope = max(0.0, float(MOTOR_TOPE_EXTRA_SEG or 0.0)) if (is_return_zero and delta_eff < 0) else 0.0
        despegue_seg = max(0.0, float(MOTOR_DESPEGUE_TOPE_SEG or 0.0)) if is_return_zero else 0.0
        tiempo_movimiento = abs(delta_eff) + extra_tope

        if is_return_zero:
            self._homed_at_launch = False
            print(
                f"⚙️ [ROBOT-MOTOR] Regresando a tope 0 desde {self.current_position}cm ({self.current_time_sec:.2f}s): "
                f"{abs(delta_eff):.2f}s + {extra_tope:.2f}s tope = {tiempo_movimiento:.2f}s (luego +{despegue_seg:.2f}s arranque)..."
            )
        else:
            self._homed_at_launch = False
            print(
                f"⚙️ [ROBOT-MOTOR] Moviendo de {self.current_position}cm ({self.current_time_sec:.2f}s) "
                f"a {target_cm}cm ({tiempo_movimiento:.2f}s puros)..."
            )

        t0_move = time.monotonic()
        if self.hardware_active and self._in1 and self._in2:
            try:
                if delta_eff > 0:
                    # Adelante (Derecha hacia los picos)
                    self._in1.off()
                    self._in2.on()
                else:
                    # Atrás (Izquierda / regreso a tope físico 0 cm)
                    self._in1.on()
                    self._in2.off()

                if self._ena is not None:
                    self._ena.value = MOTOR_VELOCIDAD
                if target_cm == 0 and delta_eff < 0 and self._limit_switch is not None:
                    # Homing con final de carrera en pasos de 20 ms usando reloj monotónico
                    hit_switch = False
                    end_time = time.monotonic() + max(0.0, tiempo_movimiento * 1.25)
                    while time.monotonic() < end_time and not self._emergency_abort:
                        if self._limit_switch.is_pressed:
                            hit_switch = True
                            break
                        time.sleep(0.02)
                    self.detener_motor()
                    if not hit_switch and not self._emergency_abort:
                        self._needs_homing = True
                        self.current_station = None
                        print("❌ [ROBOT-MOTOR] Regreso a 0 cm no confirmó final de carrera en tiempo límite.")
                        return False
                else:
                    self._interruptible_sleep(tiempo_movimiento)
                    self.detener_motor()

                # Tras tocar el tope físico 0, avanzar 0.10s a la derecha como punto de arranque fijo
                if is_return_zero and despegue_seg > 0.0 and not self._emergency_abort:
                    if not self._interruptible_sleep(0.15):
                        return False
                    self._in1.off()
                    self._in2.on()
                    if self._ena is not None:
                        self._ena.value = MOTOR_VELOCIDAD
                    self._interruptible_sleep(despegue_seg)
                    self.detener_motor()
            except Exception as e:
                print(f"❌ [ROBOT] Error en movimiento de motor: {e}")
                self.detener_motor()
                return False
        else:
            # Simulación
            self._interruptible_sleep(min(tiempo_movimiento, 1.0))
            if is_return_zero and despegue_seg > 0.0 and not self._emergency_abort:
                self._interruptible_sleep(min(despegue_seg, 0.2))

        if self._emergency_abort:
            return False

        t_real = time.monotonic() - t0_move
        self.current_position = target_cm
        self.current_time_sec = target_t
        self.current_station = target_station
        if is_return_zero:
            self._homed_at_launch = True
            self._needs_homing = False
        print(f"⚙️ [ROBOT-MOTOR] Carro en posición {self.current_position}cm ({self.current_time_sec:.2f}s | real={t_real:.2f}s).")
        return True

    def set_dry_run_mode(self, enabled: bool) -> bool:
        """Activa o desactiva el modo prueba sin bombas (el carro y la IA operan normal, relés siempre apagados)."""
        with self._lock:
            self.dry_run_mode = bool(enabled)
        if self.dry_run_mode:
            for pump_key, pump in self.pumps.items():
                try:
                    pump.off()
                except Exception as e:
                    print(f"⚠️ [ROBOT-PRUEBA] Error apagando {pump_key}: {e}")
        print(f"🧪 [ROBOT-PRUEBA] Modo prueba SIN BOMBAS {'ACTIVADO' if self.dry_run_mode else 'DESACTIVADO'}.")
        return self.dry_run_mode

    def activar_bomba(self, pump_key, amount_ml):
        """Enciende la bomba indicada por tiempo override o proporcional a mL + cebado. Retorna bool."""
        if self._emergency_abort:
            return False
        if getattr(self, "dry_run_mode", False):
            print(f"🧪 [ROBOT-PRUEBA] Modo prueba SIN BOMBAS activo: omitiendo {pump_key} ({amount_ml}mL).")
            return self._interruptible_sleep(0.8)
        overrides = getattr(self, "bombas_segundos_override", BOMBAS_SEGUNDOS_OVERRIDE) or {}
        override = float(overrides.get(pump_key, 0.0) or 0.0)
        safe_ml = max(0.0, min(float(amount_ml or 0.0), 300.0))
        if override > 0:
            tiempo_servido = override
        else:
            ml_rate = max(0.5, float(getattr(self, "bombas_ml_por_segundo", BOMBAS_ML_POR_SEGUNDO) or 15.0))
            cebado = max(0.0, float(getattr(self, "bomba_segundos_cebado", BOMBA_SEGUNDOS_CEBADO) or 0.0))
            tiempo_servido = (safe_ml / ml_rate) + cebado
        tiempo_servido = max(0.0, min(tiempo_servido, 20.0))
        print(f"💧 [ROBOT-BOMBA] Activando {pump_key} (GPIO {PUMPS_PINS.get(pump_key)}) para servir {amount_ml}mL ({tiempo_servido:.2f}s)...")

        if self.hardware_active and pump_key in self.pumps:
            try:
                pump_device = self.pumps[pump_key]
                pump_device.on()  # Activa relé en LOW (active_high=False)
                ok = self._interruptible_sleep(tiempo_servido)
                pump_device.off() # Desactiva relé
                if not ok:
                    return False
                print(f"💧 [ROBOT-BOMBA] {pump_key} servido completado.")
                return True
            except Exception as e:
                print(f"❌ [ROBOT] Error operando bomba {pump_key}: {e}")
                try:
                    if pump_key in self.pumps:
                        self.pumps[pump_key].off()
                except Exception:
                    pass
                return False
        else:
            # Simulación
            ok = self._interruptible_sleep(min(tiempo_servido, 1.5))
            if not ok:
                return False
            print(f"💧 [ROBOT-SIMULADO] {pump_key} completado.")
            return True

    def test_pump(self, pump_key, duration_sec):
        """Prueba manual segura de una bomba o del riel motor (pines reales locales)."""
        with self._lock:
            if self.is_busy:
                print("⚠️ [ROBOT-TEST] La máquina está ocupada, prueba manual omitida.")
                return False
            self.is_busy = True
            self._emergency_abort = False

        try:
            if pump_key == "rail_motor":
                dur = max(0.1, min(float(duration_sec), 1.5))
                print(f"⚙️ [ROBOT-TEST] Probando riel motor por {dur:.2f}s...")
                self.current_station = None
                self._needs_homing = True
                if self.hardware_active and self._in1 and self._in2:
                    try:
                        self._in1.off()
                        self._in2.on()
                        if self._ena is not None:
                            self._ena.value = MOTOR_VELOCIDAD
                        self._interruptible_sleep(dur)
                    finally:
                        self.detener_motor()
                else:
                    self._interruptible_sleep(min(dur, 1.0))
                self.current_time_sec = max(0.0, self.current_time_sec + dur)
                return not self._emergency_abort

            if pump_key in PUMPS_PINS:
                dur = max(0.1, min(float(duration_sec), 15.0))
                print(f"🧪 [ROBOT-TEST] Probando {pump_key} (GPIO {PUMPS_PINS.get(pump_key)}) por {dur:.2f}s...")
                if self.hardware_active and pump_key in self.pumps:
                    dev = self.pumps[pump_key]
                    try:
                        dev.on()
                        self._interruptible_sleep(dur)
                    finally:
                        dev.off()
                else:
                    self._interruptible_sleep(min(dur, 1.0))
                return not self._emergency_abort

            print(f"❌ [ROBOT-TEST] Dispositivo desconocido: '{pump_key}'")
            return False
        except Exception as e:
            print(f"❌ [ROBOT-TEST] Error probando '{pump_key}': {e}")
            return False
        finally:
            self.detener_motor()
            with self._lock:
                self.is_busy = False

    def move_to_station_dry(self, station: int) -> bool:
        """Mueve SOLO el carro a la estación 0 (tope + 0.10s) o 1..4 sin activar bombas."""
        with self._lock:
            if self.is_busy:
                return False
            self.is_busy = True
            self._emergency_abort = False
        try:
            if station == 0:
                return self.homing_tope_y_despegue()
            if station in (1, 2, 3, 4):
                if self.current_position == 0 and not self._homed_at_launch:
                    if not self.homing_tope_y_despegue():
                        return False
                key = f"pump_{station}"
                cm = BOMBAS_CONFIG.get(key, {}).get("cm", 0)
                t_sec = float(self.bombas_tiempo_motor_seg.get(key, 0.0) or 0.0)
                return self.mover_motor(cm, target_sec=t_sec if t_sec > 0 else None)
            return False
        except Exception as e:
            print(f"❌ [ROBOT-RAIL] Error moviendo a estación {station}: {e}")
            self.detener_motor()
            return False
        finally:
            self.detener_motor()
            with self._lock:
                self.is_busy = False

    def homing_origen(self):
        """Regresa el carro al tope inicial (0 cm) antes de preparar para evitar descalibración."""
        dur = max(0.0, float(MOTOR_HOMING_SEG or 0.0))
        if dur <= 0.0:
            self.current_position = 0
            self.current_time_sec = 0.0
            self.current_station = 0
            self._needs_homing = False
            return True

        print(f"🏠 [ROBOT-HOMING] Asegurando carro en origen 0 cm ({dur:.2f}s atrás)...")
        hit_switch = False
        had_error = False
        if self.hardware_active and self._in1 and self._in2:
            try:
                self._in1.on()
                self._in2.off()
                if self._ena is not None:
                    self._ena.value = MOTOR_VELOCIDAD
                if self._limit_switch is not None:
                    end_time = time.monotonic() + dur
                    while time.monotonic() < end_time and not self._emergency_abort:
                        if self._limit_switch.is_pressed:
                            hit_switch = True
                            break
                        time.sleep(0.02)
                else:
                    self._interruptible_sleep(dur)
            except Exception as e:
                had_error = True
                print(f"❌ [ROBOT-HOMING] Error durante homing: {e}")
            finally:
                self.detener_motor()
        else:
            self._interruptible_sleep(min(dur, 0.3))
            hit_switch = True

        if self._emergency_abort or had_error:
            self.current_station = None
            return False
        if self.hardware_active and self._limit_switch is not None and not hit_switch:
            print("❌ [ROBOT-HOMING] Final de carrera no confirmado en tiempo límite; abortando.")
            self.current_station = None
            return False

        self.current_position = 0
        self.current_time_sec = 0.0
        self.current_station = 0
        self._needs_homing = False
        return self._interruptible_sleep(0.3)

    @staticmethod
    def _clamp_float(val, lo, hi, fallback):
        """Convierte a float acotado dentro de [lo, hi] evitando NaN o valores inválidos."""
        try:
            f = float(val)
        except (TypeError, ValueError):
            return fallback
        if f != f:
            return fallback
        return round(max(lo, min(hi, f)), 3)

    DEFAULT_CALIBRATION = {
        "motor_tramos_seg": {"1_2": 0.85, "2_3": 1.0, "3_4": 0.7},
        "bombas_tiempo_motor_seg": {"pump_1": 1.25, "pump_2": 2.0, "pump_3": 3.05, "pump_4": 3.75},
        "bombas_segundos_override": {"pump_1": 0.0, "pump_2": 0.0, "pump_3": 0.0, "pump_4": 0.0},
        "motor_arranque_seg": 0.08,
        "motor_factor_retroceso": 0.88,
        "motor_compensacion_peso_100ml": 0.0,
        "bombas_ml_por_segundo": 40.0,
        "bomba_segundos_cebado": 0.1,
    }

    def reset_calibration(self, persist: bool = True) -> dict:
        """Restablece la calibración del carro y las bombas a los valores predeterminados de fábrica."""
        return self.apply_calibration(self.DEFAULT_CALIBRATION, persist=persist)

    def get_calibration(self) -> dict:
        """Devuelve la calibración vigente del carro y bombas en formato serializable."""
        with self._lock:
            tramos = dict(self.motor_tramos_seg or {})
            pumps_t = dict(self.bombas_tiempo_motor_seg or {})
            overrides = dict(self.bombas_segundos_override or {})
            return {
                "motor_tramos_seg": {
                    k: round(float(tramos.get(k, 0.0) or 0.0), 3)
                    for k in ("1_2", "2_3", "3_4")
                },
                "bombas_tiempo_motor_seg": {
                    k: round(float(pumps_t.get(k, 0.0) or 0.0), 3)
                    for k in ("pump_1", "pump_2", "pump_3", "pump_4")
                },
                "bombas_segundos_override": {
                    k: round(float(overrides.get(k, 0.0) or 0.0), 3)
                    for k in ("pump_1", "pump_2", "pump_3", "pump_4")
                },
                "motor_arranque_seg": round(float(self.motor_arranque_seg), 3),
                "motor_factor_retroceso": round(float(self.motor_factor_retroceso), 3),
                "motor_compensacion_peso_100ml": round(float(self.motor_compensacion_peso_100ml), 3),
                "bombas_ml_por_segundo": round(float(self.bombas_ml_por_segundo), 3),
                "bomba_segundos_cebado": round(float(self.bomba_segundos_cebado), 3),
                "revision": int(self.calibration_revision),
            }

    def apply_calibration(self, data: dict, persist: bool = True) -> dict:
        """Aplica calibración en memoria con rangos seguros y opcionalmente la persiste en config.py."""
        if not isinstance(data, dict):
            return self.get_calibration()

        with self._lock:
            tramos_in = data.get("motor_tramos_seg") if isinstance(data.get("motor_tramos_seg"), dict) else {}
            for k in ("1_2", "2_3", "3_4"):
                if k in tramos_in:
                    curr = float(self.motor_tramos_seg.get(k, 0.65) or 0.65)
                    self.motor_tramos_seg[k] = self._clamp_float(tramos_in[k], 0.1, 10.0, curr)

            pumps_in = data.get("bombas_tiempo_motor_seg") if isinstance(data.get("bombas_tiempo_motor_seg"), dict) else {}
            for k in ("pump_1", "pump_2", "pump_3", "pump_4"):
                if k in pumps_in:
                    curr = float(self.bombas_tiempo_motor_seg.get(k, 1.0) or 1.0)
                    self.bombas_tiempo_motor_seg[k] = self._clamp_float(pumps_in[k], 0.1, 10.0, curr)

            overrides_in = data.get("bombas_segundos_override") if isinstance(data.get("bombas_segundos_override"), dict) else {}
            for k in ("pump_1", "pump_2", "pump_3", "pump_4"):
                if k in overrides_in:
                    curr = float(self.bombas_segundos_override.get(k, 0.0) or 0.0)
                    self.bombas_segundos_override[k] = self._clamp_float(overrides_in[k], 0.0, 15.0, curr)

            if "motor_arranque_seg" in data:
                self.motor_arranque_seg = self._clamp_float(data["motor_arranque_seg"], 0.0, 0.5, self.motor_arranque_seg)
            if "motor_factor_retroceso" in data:
                self.motor_factor_retroceso = self._clamp_float(data["motor_factor_retroceso"], 0.5, 1.5, self.motor_factor_retroceso)
            if "motor_compensacion_peso_100ml" in data:
                self.motor_compensacion_peso_100ml = self._clamp_float(
                    data["motor_compensacion_peso_100ml"], 0.0, 0.4, self.motor_compensacion_peso_100ml
                )
            if "bombas_ml_por_segundo" in data:
                self.bombas_ml_por_segundo = self._clamp_float(data["bombas_ml_por_segundo"], 0.5, 60.0, self.bombas_ml_por_segundo)
            if "bomba_segundos_cebado" in data:
                self.bomba_segundos_cebado = self._clamp_float(data["bomba_segundos_cebado"], 0.0, 5.0, self.bomba_segundos_cebado)

            self.calibration_revision += 1

            # Mantener módulo config sincronizado en memoria
            import config as _cfg
            _cfg.MOTOR_TRAMOS_SEG.update(self.motor_tramos_seg)
            _cfg.BOMBAS_TIEMPO_MOTOR_SEG.update(self.bombas_tiempo_motor_seg)
            _cfg.BOMBAS_SEGUNDOS_OVERRIDE.update(self.bombas_segundos_override)
            _cfg.MOTOR_ARRANQUE_SEG = self.motor_arranque_seg
            _cfg.MOTOR_FACTOR_RETROCESO = self.motor_factor_retroceso
            _cfg.MOTOR_COMPENSACION_PESO_POR_100ML = self.motor_compensacion_peso_100ml
            _cfg.BOMBAS_ML_POR_SEGUNDO = self.bombas_ml_por_segundo
            _cfg.BOMBA_SEGUNDOS_CEBADO = self.bomba_segundos_cebado
            _cfg.CALIBRATION_REVISION = self.calibration_revision

        cal = self.get_calibration()
        if persist:
            self._persist_calibration_to_config(cal)
        print(
            f"🔧 [ROBOT] Calibración aplicada en vivo: tramos={cal['motor_tramos_seg']} "
            f"peso={cal['motor_compensacion_peso_100ml']}/100mL caudal={cal['bombas_ml_por_segundo']}mL/s"
        )
        return cal

    def _persist_calibration_to_config(self, cal: dict):
        """Persiste en config.py los valores calibrados para sobrevivir reinicios."""
        cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.py")
        if not os.path.exists(cfg_path):
            return
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                content = f.read()

            scalars = {
                "MOTOR_ARRANQUE_SEG": cal["motor_arranque_seg"],
                "MOTOR_FACTOR_RETROCESO": cal["motor_factor_retroceso"],
                "MOTOR_COMPENSACION_PESO_POR_100ML": cal["motor_compensacion_peso_100ml"],
                "BOMBAS_ML_POR_SEGUNDO": cal["bombas_ml_por_segundo"],
                "BOMBA_SEGUNDOS_CEBADO": cal["bomba_segundos_cebado"],
                "CALIBRATION_REVISION": cal["revision"],
            }
            for var_name, val in scalars.items():
                content = re.sub(
                    rf"^({var_name}\s*=\s*)([0-9]+(?:\.[0-9]+)?)",
                    rf"\g<1>{val}",
                    content,
                    count=1,
                    flags=re.MULTILINE,
                )

            def _replace_dict_keys(text: str, dict_name: str, mapping: dict) -> str:
                m = re.search(rf"^{dict_name}\s*=\s*\{{.*?\}}", text, flags=re.MULTILINE | re.DOTALL)
                if not m:
                    return text
                block = m.group(0)
                for k, v in mapping.items():
                    block = re.sub(
                        rf'("{re.escape(k)}"\s*:\s*)([0-9]+(?:\.[0-9]+)?)',
                        rf"\g<1>{v}",
                        block,
                    )
                return text[:m.start()] + block + text[m.end():]

            content = _replace_dict_keys(content, "BOMBAS_TIEMPO_MOTOR_SEG", cal["bombas_tiempo_motor_seg"])
            content = _replace_dict_keys(content, "MOTOR_TRAMOS_SEG", cal["motor_tramos_seg"])
            content = _replace_dict_keys(content, "BOMBAS_SEGUNDOS_OVERRIDE", cal["bombas_segundos_override"])

            tmp_path = f"{cfg_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
            os.replace(tmp_path, cfg_path)
            print("💾 [ROBOT] Calibración guardada en config.py.")
        except Exception as e:
            print(f"⚠️ [ROBOT] No se pudo guardar calibración en config.py: {e}")

    def execute_dispense(self, dispense_data, on_step_completed=None):
        """
        Ejecuta de forma síncrona/hilo-segura la secuencia de pasos recibida en:
        [DISPENSE: {"trago": "<nombre>", "steps": [{"pump": "pump_1", "amount_ml": 45, "cm": 10}, ...]}]
        """
        if REQUIRE_CUP_SENSOR and not self.is_cup_detected():
            print("⚠️ [ROBOT] No se detectó vaso en el sensor (GPIO / ESP32). Dispensado cancelado.")
            return False

        with self._lock:
            if self.is_busy:
                print("⚠️ [ROBOT] La máquina ya está ocupada preparando una bebida.")
                return False

            self.is_busy = True
            self._emergency_abort = False

        try:
            cal_snapshot = self.get_calibration()
            trago = dispense_data.get("trago", "Bebida")
            self.current_drink = trago
            steps = dispense_data.get("steps", [])

            # Si no vienen pasos explícitos pero sí el nombre del trago, resolverlos desde RECETAS_COCTELES
            if not steps and trago:
                steps = self._resolve_steps_for_drink(trago)

            if not steps:
                print(f"❌ [ROBOT] No se encontraron pasos de dispensado para '{trago}'.")
                return False

            print(f"\n🍹 ==================================================")
            print(f"🍹 [DISPENSADOR] Iniciando preparación de '{trago}' ({len(steps)} pasos | rev={cal_snapshot.get('revision', 1)})")
            print(f"🍹 ==================================================")

            # Ordenar los pasos por estación/tiempo para minimizar desplazamientos innecesarios
            steps_sorted = sorted(
                steps,
                key=lambda s: (float(self.bombas_tiempo_motor_seg.get(s.get("pump"), 0.0) or 0.0) or s.get("cm", 0) * SEGUNDOS_POR_CM),
            )
            self.total_steps = len(steps_sorted)
            completed_steps = []
            # Vaso arranca vacío de líquido (solo hielo) -> load_factor = 1.00
            self.current_liquid_ml = 0.0

            if float(MOTOR_HOMING_SEG or 0.0) > 0.0 and (MOTOR_HOMING_SIEMPRE or self._needs_homing):
                if not self.homing_origen():
                    return False
            elif self.current_position != 0 or self.current_time_sec > 0.01:
                if not self.mover_motor(0, target_sec=0.0):
                    return False
            elif not self._homed_at_launch:
                if not self.homing_tope_y_despegue():
                    return False

            for idx, step in enumerate(steps_sorted, 1):
                if self._emergency_abort:
                    print("🛑 [ROBOT] Preparación abortada por parada de emergencia.")
                    return False

                pump_key = step.get("pump")
                amount_ml = step.get("amount_ml", 20)
                target_cm = BOMBAS_CONFIG.get(pump_key, {}).get("cm", step.get("cm", 0))
                raw_t = float(self.bombas_tiempo_motor_seg.get(pump_key, 0.0) or 0.0)
                self.current_step_index = idx
                self.current_step_info = f"paso {idx} de {self.total_steps} ({amount_ml} mL en {pump_key})"

                print(f"\n📌 [Paso {idx}/{self.total_steps}] Moviendo a {target_cm}cm para bomba '{pump_key}'...")
                if not self.mover_motor(target_cm, target_sec=raw_t if raw_t > 0 else None):
                    print(f"❌ [ROBOT] Fallo moviendo el carro a {target_cm}cm; abortando receta.")
                    return False
                if not self._interruptible_sleep(0.4):
                    return False

                if not self.activar_bomba(pump_key, amount_ml):
                    print(f"❌ [ROBOT] Fallo operando bomba '{pump_key}'; abortando receta.")
                    return False
                if self._emergency_abort:
                    return False
                # Sumar el líquido recién servido para compensar el peso en el siguiente tramo y regreso
                self.current_liquid_ml += max(0.0, min(float(amount_ml or 0.0), 300.0))
                completed_steps.append(step)
                if on_step_completed:
                    try:
                        on_step_completed(idx, self.total_steps, trago)
                    except Exception:
                        pass
                self._interruptible_sleep(0.4)  # Evitar goteo al reiniciar movimiento

            # Descontar stock solo si DESCONTAR_INVENTARIO está activo (desactivado en modo pruebas)
            if DESCONTAR_INVENTARIO and (self.hardware_active or dispense_data.get("deduct_inventory")):
                self.deduct_inventory_ml(completed_steps)

            # Al finalizar todos los ingredientes, regresar a Home (0 cm)
            print("\n⚙️ [ROBOT] Preparación completada. Regresando carro a la posición inicial (0cm)...")
            if not self.mover_motor(0, target_sec=0.0):
                return False
            self._interruptible_sleep(0.5)

            print(f"✅ [ROBOT] ¡'{trago}' servido con éxito!")
            return True

        except Exception as e:
            print(f"❌ [ROBOT] Error durante la ejecución de dispensado: {e}")
            self.detener_motor()
            return False
        finally:
            self.current_drink = None
            self.current_step_index = 0
            self.total_steps = 0
            self.current_step_info = ""
            self.current_liquid_ml = 0.0
            with self._lock:
                self.is_busy = False

    LEGACY_DRINK_ALIASES = {
        "1": "Destornillador",
        "bebida 1": "Destornillador",
        "paloma": "Destornillador",
        "destornillador": "Destornillador",
        "screwdriver": "Destornillador",
        "2": "Vodka Toronja Fizz",
        "bebida 2": "Vodka Toronja Fizz",
        "margarita con toronja": "Vodka Toronja Fizz",
        "margarita": "Vodka Toronja Fizz",
        "vodka toronja fizz": "Vodka Toronja Fizz",
        "toronja fizz": "Vodka Toronja Fizz",
        "3": "Tropical Fizz",
        "bebida 3": "Tropical Fizz",
        "tequila citrus": "Tropical Fizz",
        "tropical fizz": "Tropical Fizz",
        "4": "Orange Citrus",
        "bebida 4": "Orange Citrus",
        "paloma dulce": "Orange Citrus",
        "orange citrus": "Orange Citrus",
        "5": "Toronja Fresh",
        "bebida 5": "Toronja Fresh",
        "toronja fresh": "Toronja Fresh",
        "6": "Tropical Zero",
        "bebida 6": "Tropical Zero",
        "tropical zero": "Tropical Zero",
        "7": "Citrus Natural",
        "bebida 7": "Citrus Natural",
        "citrus natural": "Citrus Natural",
    }

    def canonical_drink_name(self, drink_name):
        """Normaliza nombres heredados o números ('1'..'6', 'Paloma', 'Kamikaze') al nombre oficial del catálogo."""
        raw = (drink_name or "").strip()
        if not raw:
            return raw
        key = "".join(c for c in unicodedata.normalize("NFD", raw) if unicodedata.category(c) != "Mn").lower().strip()
        if key in self.LEGACY_DRINK_ALIASES:
            return self.LEGACY_DRINK_ALIASES[key]
        for alias, canonical in sorted(self.LEGACY_DRINK_ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True):
            if len(alias) >= 5 and alias in key:
                return canonical
        return raw

    def _resolve_steps_for_drink(self, drink_name):
        """Resuelve los pasos de bomba y posición para un trago a partir de BOMBAS_CONFIG y RECETAS_COCTELES."""
        drink_name = self.canonical_drink_name(drink_name)
        def clean(s):
            return "".join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn').lower().strip()

        target_clean = clean(drink_name)
        recipe = None

        for name, r in RECETAS_COCTELES.items():
            if clean(name) == target_clean:
                recipe = r
                break

        if recipe is None and target_clean:
            for name, r in sorted(RECETAS_COCTELES.items(), key=lambda kv: len(clean(kv[0])), reverse=True):
                name_clean = clean(name)
                if name_clean in target_clean or target_clean in name_clean:
                    recipe = r
                    break

        if not recipe:
            return []

        steps = []
        for ingrediente, ml in recipe.items():
            ing_clean = clean(ingrediente)
            found_pump = None
            target_cm = 0

            for pump_id, pump_info in BOMBAS_CONFIG.items():
                if clean(pump_info.get("ingrediente")) == ing_clean:
                    found_pump = pump_id
                    target_cm = pump_info.get("cm", 0)
                    break

            if found_pump:
                steps.append({
                    "pump": found_pump,
                    "amount_ml": ml,
                    "cm": target_cm
                })

        steps.sort(
            key=lambda s: (
                float(self.bombas_tiempo_motor_seg.get(s.get("pump"), 0.0) or 0.0)
                or s.get("cm", 0) * SEGUNDOS_POR_CM
            )
        )
        return steps

    def send_drink_command(self, robot_command):
        """Compatibilidad con versiones anteriores."""
        drink_name = robot_command
        if robot_command.startswith("PREPARAR:"):
            drink_name = robot_command.replace("PREPARAR:", "", 1).strip()
        steps = self._resolve_steps_for_drink(drink_name)
        return self.execute_dispense({"trago": drink_name, "steps": steps})

    def wait_for_drink_ready(self, timeout=120):
        """Espera a que el dispensador termine de servir."""
        start = time.time()
        while time.time() - start < timeout:
            if not self.is_busy:
                return True
            time.sleep(0.5)
        return True

    def cleanup(self):
        """Libera todos los pines GPIO al apagar el sistema."""
        self.detener_motor()
        for pump in self.pumps.values():
            try:
                pump.off()
                pump.close()
            except Exception:
                pass
        if self._ena:
            try: self._ena.close()
            except Exception: pass
        if self._in1:
            try: self._in1.close()
            except Exception: pass
        if self._in2:
            try: self._in2.close()
            except Exception: pass
