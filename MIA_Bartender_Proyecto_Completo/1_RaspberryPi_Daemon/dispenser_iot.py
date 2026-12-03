#!/usr/bin/env python3
"""
MIA Bartender - IoT Hardware Agent (Firebase Realtime Database)
Este script corre exclusivamente en segundo plano en la Raspberry Pi.
- Consumo mínimo de recursos (< 20 MB RAM, < 0.2% CPU).
- No requiere navegador web ni entorno gráfico en la Raspberry Pi.
- Escucha órdenes en tiempo real desde Firebase y ejecuta los motores y bombas físicas.
"""

import os
import sys
import time
import json
import requests
import threading

try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

# Asegurar importación de módulos locales de MIA
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

from robot_control import RobotControl

FIREBASE_DATABASE_URL = "https://mia-bartender-default-rtdb.firebaseio.com"

class DispenserIoT:
    def __init__(self):
        print("🤖 [MIA-IoT] Inicializando controlador físico de hardware...")
        self.robot = RobotControl()
        self.running = True
        self.last_order_id = None
        self.last_test_id = None
        self.last_config_hash = None
        print("✅ [MIA-IoT] Robot listo. Conectando con Firebase Realtime Database...")

    def update_telemetry(self, status, action, step=0, total_steps=0):
        try:
            payload = {
                "status": status,
                "action": action,
                "step": step,
                "total_steps": total_steps,
                "timestamp": int(time.time() * 1000)
            }
            requests.patch(f"{FIREBASE_DATABASE_URL}/dispenser/telemetry.json", json=payload, timeout=5)
        except Exception as e:
            print(f"⚠️ [MIA-IoT] Error enviando telemetría: {e}")

    def heartbeat_worker(self):
        """Envía latido cada 6 segundos usando sesión persistente para mínimo consumo"""
        session = requests.Session()
        while self.running:
            try:
                payload = {
                    "online": True,
                    "timestamp": int(time.time() * 1000),
                    "is_busy": self.robot.is_busy,
                    "hardware_active": self.robot.hardware_active
                }
                session.patch(f"{FIREBASE_DATABASE_URL}/dispenser/heartbeat.json", json=payload, timeout=5)
            except Exception:
                pass
            time.sleep(6)

    def listen_and_execute(self):
        # Iniciar hilo de latido
        threading.Thread(target=self.heartbeat_worker, daemon=True).start()
        print(f"📡 [MIA-IoT] Escuchando pedidos en {FIREBASE_DATABASE_URL}/dispenser ...")
        self.update_telemetry("idle", "Robot listo en espera de órdenes")

        session = requests.Session()
        last_config_check = 0.0

        while self.running:
            now = time.time()
            try:
                # 0. Sincronizar configuración viva de bombas, pines y recetas cada 4 segundos
                if now - last_config_check > 4.0:
                    last_config_check = now
                    try:
                        cfg_resp = session.get(f"{FIREBASE_DATABASE_URL}/config.json", timeout=3)
                        if cfg_resp.status_code == 200:
                            cfg_data = cfg_resp.json()
                            cfg_str = json.dumps(cfg_data, sort_keys=True)
                            if cfg_str != self.last_config_hash:
                                self.last_config_hash = cfg_str
                                print("⚙️ [MIA-IoT] Sincronizando configuración dinámica desde Firebase...")
                                self.robot.update_config(cfg_data)
                    except Exception as e:
                        pass

                # OPTIMIZACIÓN: Leer nodo raíz /dispenser.json en UNA SOLA llamada HTTP (reduce peticiones en 75%)
                resp = session.get(f"{FIREBASE_DATABASE_URL}/dispenser.json", timeout=4)
                if resp.status_code == 200:
                    data = resp.json() or {}
                    
                    # 1. Comprobar si hay parada de emergencia
                    emerg_data = data.get("emergency")
                    if emerg_data and emerg_data.get("stop"):
                        print("🛑 [MIA-IoT] ¡Parada de emergencia recibida!")
                        self.robot.emergency_stop()
                        session.delete(f"{FIREBASE_DATABASE_URL}/dispenser/emergency.json", timeout=3)

                    # 2. Comprobar si hay solicitud de prueba manual de motor/bomba
                    test_req = data.get("manual_test")
                    if test_req and isinstance(test_req, dict):
                        test_id = test_req.get("id")
                        t_status = test_req.get("status")
                        t_pump = test_req.get("pump")
                        t_duration = float(test_req.get("duration_seconds", 3.0))

                        if t_status == "pending" and test_id != self.last_test_id:
                            self.last_test_id = test_id
                            print(f"\n🧪 [MIA-IoT] ¡PRUEBA MANUAL SOLICITADA!: Bomba '{t_pump}' por {t_duration}s")
                            session.patch(
                                f"{FIREBASE_DATABASE_URL}/dispenser/manual_test.json",
                                json={"status": "running", "id": test_id},
                                timeout=4
                            )
                            self.update_telemetry("busy", f"Probando {t_pump} por {t_duration:.1f}s...")
                            success = self.robot.test_pump(t_pump, t_duration)
                            res_status = "completed" if success else "error"
                            session.patch(
                                f"{FIREBASE_DATABASE_URL}/dispenser/manual_test.json",
                                json={"status": res_status, "id": test_id, "completed_at": int(time.time() * 1000)},
                                timeout=4
                            )
                            self.update_telemetry("idle", f"Prueba de {t_pump} finalizada ({res_status})")

                    # 3. Leer orden de cóctel actual
                    order = data.get("order")
                    if order and isinstance(order, dict):
                        order_id = order.get("id")
                        status = order.get("status")
                        drink = order.get("drink")

                        if status == "pending" and order_id != self.last_order_id:
                            self.last_order_id = order_id
                            print(f"\n🍹 [MIA-IoT] ¡NUEVA ORDEN RECIBIDA!: '{drink}' (ID: {order_id})")

                            # 1. Marcar como preparing en Firebase confirmando siempre el nombre de la bebida
                            session.patch(
                                f"{FIREBASE_DATABASE_URL}/dispenser/order.json",
                                json={"status": "preparing", "drink": drink, "id": order_id},
                                timeout=5
                            )
                            self.update_telemetry("busy", f"Iniciando preparación de {drink}...")

                            # 2. Callback para actualizar progreso paso a paso
                            def on_step(idx, total, trago_name):
                                print(f"⚙️ [MIA-IoT] Paso {idx}/{total} completado para {trago_name}")
                                self.update_telemetry(
                                    "busy",
                                    f"Sirviendo {drink}: paso {idx} de {total}...",
                                    step=idx,
                                    total_steps=total
                                )

                            # 3. Ejecutar dispensado físico / simulado
                            success = self.robot.execute_dispense(
                                {"trago": drink, "deduct_inventory": True},
                                on_step_completed=on_step
                            )

                            # 4. Marcar como completado confirmando siempre el nombre de la bebida
                            if success:
                                print(f"✅ [MIA-IoT] Bebida '{drink}' completada exitosamente.")
                                session.patch(
                                    f"{FIREBASE_DATABASE_URL}/dispenser/order.json",
                                    json={
                                        "status": "completed",
                                        "drink": drink,
                                        "id": order_id,
                                        "completed_at": int(time.time() * 1000)
                                    },
                                    timeout=5
                                )
                                self.update_telemetry("idle", f"¡{drink} servida con éxito!")
                            else:
                                print(f"❌ [MIA-IoT] Error o aborto al servir '{drink}'.")
                                session.patch(
                                    f"{FIREBASE_DATABASE_URL}/dispenser/order.json",
                                    json={"status": "error", "drink": drink, "id": order_id},
                                    timeout=5
                                )
                                self.update_telemetry("idle", f"Error preparando {drink}.")

            except requests.exceptions.RequestException:
                pass
            except Exception as e:
                print(f"⚠️ [MIA-IoT] Excepción en ciclo de control: {e}")

            time.sleep(1.5)

if __name__ == "__main__":
    agent = DispenserIoT()
    try:
        agent.listen_and_execute()
    except KeyboardInterrupt:
        print("\n👋 [MIA-IoT] Deteniendo agente.")
