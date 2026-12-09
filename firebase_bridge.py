"""
MIA - Puente en la nube con Firebase Realtime Database.
Conecta el servidor monolítico local (server.py + RobotControl calibrado) con la App Android
y la Web Kiosk (https://mia-bartender.web.app/) sin tocar ni sobrescribir pines GPIO locales.
"""

import socket
import threading
import time
import requests

from config import (
    FIREBASE_DATABASE_URL,
    FIREBASE_POLL_INTERVAL,
    FIREBASE_HEARTBEAT_INTERVAL,
)


class FirebaseBridge:
    """Sincroniza latido, telemetría, pedidos, pruebas manuales y parada de emergencia vía Firebase."""

    def __init__(
        self,
        mia,
        socketio=None,
        db_url=FIREBASE_DATABASE_URL,
        poll_interval=FIREBASE_POLL_INTERVAL,
        heartbeat_interval=FIREBASE_HEARTBEAT_INTERVAL,
    ):
        self.mia = mia
        self.socketio = socketio
        self.db_url = (db_url or "").rstrip("/")
        self.poll_interval = max(0.5, float(poll_interval))
        self.heartbeat_interval = max(2.0, float(heartbeat_interval))

        self.last_order_id = None
        self.last_test_id = None
        self.last_calibration_ts = None
        self._seeded = False
        self._stop_event = threading.Event()
        self._threads = []
        self._offline_logged = False

    def start(self):
        """Inicia los hilos daemon de latido y escucha de órdenes en Firebase."""
        if not self.db_url:
            print("⚠️ [FIREBASE] FIREBASE_DATABASE_URL vacío; puente desactivado.")
            return
        if self._threads:
            return
        self._stop_event.clear()
        t_hb = threading.Thread(target=self._heartbeat_worker, daemon=True, name="Firebase-Heartbeat")
        t_poll = threading.Thread(target=self._poll_worker, daemon=True, name="Firebase-Poll")
        t_hb.start()
        t_poll.start()
        self._threads = [t_hb, t_poll]
        print(f"☁️ [FIREBASE] Puente conectado en segundo plano hacia {self.db_url}")

    def stop(self):
        """Detiene limpiamente los hilos del puente Firebase."""
        self._stop_event.set()

    def _patch(self, session, path, payload, timeout=4.0):
        try:
            resp = session.patch(f"{self.db_url}{path}", json=payload, timeout=timeout)
            if resp.status_code >= 400 and not self._offline_logged:
                print(f"⚠️ [FIREBASE] HTTP {resp.status_code} enviando {path}")
        except Exception as e:
            if not self._offline_logged:
                print(f"⚠️ [FIREBASE] Error enviando {path}: {e}")

    def _delete(self, session, path, timeout=3.0):
        try:
            session.delete(f"{self.db_url}{path}", timeout=timeout)
        except Exception as e:
            if not self._offline_logged:
                print(f"⚠️ [FIREBASE] Error limpiando {path}: {e}")

    def _update_telemetry(self, session, status, action, step=0, total_steps=0):
        payload = {
            "status": status,
            "action": action,
            "step": step,
            "total_steps": total_steps,
            "timestamp": int(time.time() * 1000),
        }
        self._patch(session, "/dispenser/telemetry.json", payload, timeout=4.0)

    def publish_calibration(self, session=None):
        """Publica la calibración actual de la Raspberry Pi hacia Firebase."""
        robot = getattr(self.mia, "robot", None)
        if not robot or not hasattr(robot, "get_calibration") or not self.db_url:
            return
        cal = robot.get_calibration()
        ts = int(time.time() * 1000)
        cal["updated_at"] = ts
        cal["source"] = "pi"
        self.last_calibration_ts = ts
        req_session = session or requests
        try:
            req_session.patch(f"{self.db_url}/dispenser/calibration.json", json=cal, timeout=4.0)
        except Exception as e:
            if not self._offline_logged:
                print(f"⚠️ [FIREBASE] Error enviando calibración: {e}")

    def _seed_initial_ids(self, session):
        """Registra IDs ya procesados al arrancar para evitar re-ejecutar órdenes viejas."""
        try:
            resp = session.get(f"{self.db_url}/dispenser.json", timeout=4.0)
            if resp.status_code != 200:
                return False
            data = resp.json() or {}
            order = data.get("order")
            if isinstance(order, dict) and order.get("status") != "pending":
                self.last_order_id = order.get("id")
            test_req = data.get("manual_test")
            if isinstance(test_req, dict) and test_req.get("status") != "pending":
                self.last_test_id = test_req.get("id")
            cal = data.get("calibration")
            if (
                not isinstance(cal, dict)
                or cal.get("source") == "pi"
                or not isinstance(cal.get("motor_tramos_seg"), dict)
                or not isinstance(cal.get("bombas_segundos_override"), dict)
            ):
                self.publish_calibration(session)
            else:
                # Nunca sobrescribir config.py local al arrancar/reconectar con una calibración vieja de la nube;
                # solo aplicar cambios NUEVOS guardados por el usuario después de conectar.
                self.last_calibration_ts = cal.get("updated_at")
            self._seeded = True
            return True
        except Exception:
            return False

    @staticmethod
    def _get_local_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return ""

    def _heartbeat_worker(self):
        session = requests.Session()
        mdns_host = f"{socket.gethostname().lower()}.local"
        while not self._stop_event.is_set():
            try:
                robot = getattr(self.mia, "robot", None)
                payload = {
                    "online": True,
                    "timestamp": int(time.time() * 1000),
                    "is_busy": bool(getattr(robot, "is_busy", False)),
                    "hardware_active": bool(getattr(robot, "hardware_active", False)),
                    "local_ip": self._get_local_ip(),
                    "hostname": mdns_host,
                }
                session.patch(f"{self.db_url}/dispenser/heartbeat.json", json=payload, timeout=5.0)
            except Exception:
                pass
            self._stop_event.wait(self.heartbeat_interval)

    def _handle_emergency(self, session):
        print("🛑 [FIREBASE] ¡Parada de emergencia recibida desde App/Web!")
        if hasattr(self.mia, "clear_order_queue"):
            self.mia.clear_order_queue()
        robot = self.mia.robot
        robot.emergency_stop()
        if getattr(self.mia, "voice", None):
            self.mia.voice.clear_queue()
        if self.socketio:
            self.socketio.emit("stop_audio")
        self.mia.set_state("idle", "Parada de emergencia activada")
        self._delete(session, "/dispenser/emergency.json")
        self._update_telemetry(session, "idle", "Parada de emergencia activada")

    def _handle_manual_test(self, session, test_req):
        test_id = test_req.get("id")
        t_status = test_req.get("status")
        t_pump = test_req.get("pump")
        if t_status != "pending" or not test_id or test_id == self.last_test_id:
            return

        self.last_test_id = test_id
        try:
            t_duration = float(test_req.get("duration_seconds", 2.0))
        except (TypeError, ValueError):
            t_duration = 2.0

        print(f"🧪 [FIREBASE] Prueba manual solicitada: {t_pump} ({t_duration:.2f}s)")
        self._patch(session, "/dispenser/manual_test.json", {"status": "running", "id": test_id})
        self._update_telemetry(session, "busy", f"Probando {t_pump} por {t_duration:.1f}s...")

        def _run_test():
            worker_session = requests.Session()
            try:
                success = self.mia.robot.test_pump(t_pump, t_duration)
                res_status = "completed" if success else "error"
                self._patch(
                    worker_session,
                    "/dispenser/manual_test.json",
                    {"status": res_status, "id": test_id, "completed_at": int(time.time() * 1000)},
                )
                self._update_telemetry(worker_session, "idle", f"Prueba de {t_pump} finalizada ({res_status})")
            finally:
                worker_session.close()

        threading.Thread(target=_run_test, daemon=True, name="Firebase-ManualTest").start()

    def _handle_order(self, session, order):
        order_id = order.get("id")
        status = order.get("status")
        drink = (order.get("drink") or "").strip()
        if status != "pending" or not order_id or order_id == self.last_order_id:
            return

        self.last_order_id = order_id
        robot = self.mia.robot
        if hasattr(robot, "canonical_drink_name"):
            drink = robot.canonical_drink_name(drink)
        steps = robot._resolve_steps_for_drink(drink)
        if not drink or not steps:
            print(f"❌ [FIREBASE] Bebida no reconocida: '{drink}'")
            self._patch(session, "/dispenser/order.json", {"status": "error", "drink": drink, "id": order_id})
            self._update_telemetry(session, "idle", f"Bebida '{drink}' no disponible.")
            return

        print(f"\n🍹 [FIREBASE] ¡Orden recibida desde App/Web!: '{drink}' (ID: {order_id})")

        def on_step(idx, total, _trago):
            step_session = requests.Session()
            try:
                self._update_telemetry(
                    step_session,
                    "busy",
                    f"Sirviendo {drink}: paso {idx} de {total}...",
                    step=idx,
                    total_steps=total,
                )
            finally:
                step_session.close()

        def on_complete(success, _drink_name):
            worker_session = requests.Session()
            try:
                if success:
                    self._patch(
                        worker_session,
                        "/dispenser/order.json",
                        {
                            "status": "completed",
                            "drink": drink,
                            "id": order_id,
                            "completed_at": int(time.time() * 1000),
                        },
                    )
                    self._update_telemetry(worker_session, "idle", f"¡{drink} servida con éxito!")
                    if self.socketio and getattr(self.mia, "brain", None):
                        self.socketio.emit("menu_update", {"drinks": self.mia.brain.get_menu(only_available=False)})
                    if getattr(self.mia, "voice", None):
                        self.mia.voice.speak_async(f"Aquí tienes tu {drink}. No digo el nombre porque después se emocionan.")
                else:
                    self._patch(worker_session, "/dispenser/order.json", {"status": "error", "drink": drink, "id": order_id})
                    self._update_telemetry(worker_session, "idle", f"Preparación de {drink} detenida o con error.")
                    if getattr(self.mia, "voice", None):
                        self.mia.voice.speak_async(f"Se detuvo la preparación de tu {drink}.")
            finally:
                worker_session.close()

        ok, q_status = self.mia.enqueue_dispense(
            {"trago": drink, "steps": steps},
            source="firebase",
            on_step=on_step,
            on_complete=on_complete,
        )
        if not ok:
            self._patch(session, "/dispenser/order.json", {"status": "error", "drink": drink, "id": order_id})
            self._update_telemetry(session, "busy", "Cola de pedidos llena, intenta en unos segundos.")
            return

        if q_status == "queued":
            self._patch(session, "/dispenser/order.json", {"status": "queued", "drink": drink, "id": order_id})
            self._update_telemetry(session, "busy", f"En cola: esperando turno para {drink}...")
            if getattr(self.mia, "voice", None):
                self.mia.voice.speak_async(f"Pedido recibido desde la app. Dejé tu {drink} en cola.")
        else:
            self._patch(session, "/dispenser/order.json", {"status": "preparing", "drink": drink, "id": order_id})
            self._update_telemetry(session, "busy", f"Iniciando preparación de {drink}...")
            self.mia.set_state("preparing_drink", drink)
            if getattr(self.mia, "voice", None):
                self.mia.voice.speak_async(f"Pedido recibido desde la app. Preparando tu {drink}.")

    def _handle_dispenser_data(self, session, data):
        if not isinstance(data, dict):
            return
        emerg = data.get("emergency")
        if isinstance(emerg, dict) and emerg.get("stop"):
            self._handle_emergency(session)
            return

        cal = data.get("calibration")
        if isinstance(cal, dict):
            cal_ts = cal.get("updated_at")
            if cal.get("source") != "pi" and cal_ts and cal_ts != self.last_calibration_ts:
                robot = getattr(self.mia, "robot", None)
                remote_rev = cal.get("revision")
                curr_rev = getattr(robot, "calibration_revision", 1) if robot else 1
                if remote_rev is not None and int(remote_rev) < int(curr_rev):
                    self.last_calibration_ts = cal_ts
                    print(f"⚠️ [FIREBASE] Calibración remota obsoleta ignorada (rev {remote_rev} < {curr_rev}).")
                elif robot and getattr(robot, "is_busy", False):
                    # Aplazar hasta que termine la bebida actual para no cambiar tiempos a mitad de receta
                    pass
                elif robot and hasattr(robot, "apply_calibration"):
                    self.last_calibration_ts = cal_ts
                    robot.apply_calibration(cal, persist=True)
                    print("🔧 [FIREBASE] Calibración aplicada y guardada en config.py.")
                    self._patch(session, "/dispenser/calibration.json", {"applied_at": int(time.time() * 1000)})

        test_req = data.get("manual_test")
        if isinstance(test_req, dict):
            self._handle_manual_test(session, test_req)

        order = data.get("order")
        if isinstance(order, dict):
            self._handle_order(session, order)

    def _poll_worker(self):
        session = requests.Session()
        if self._seed_initial_ids(session):
            self._update_telemetry(session, "idle", "Robot listo en espera de órdenes")

        while not self._stop_event.is_set():
            try:
                if not self._seeded:
                    if self._seed_initial_ids(session):
                        if self._offline_logged:
                            print("✅ [FIREBASE] Conexión con la nube restablecida (calibración local preservada).")
                            self._offline_logged = False
                        self._update_telemetry(session, "idle", "Robot listo en espera de órdenes")
                    else:
                        if not self._offline_logged:
                            print("⚠️ [FIREBASE] Sin conexión con Firebase, continuando en modo local/offline...")
                            self._offline_logged = True
                        self._stop_event.wait(4.0)
                        continue

                resp = session.get(f"{self.db_url}/dispenser.json", timeout=4.0)
                if resp.status_code == 200:
                    if self._offline_logged:
                        print("✅ [FIREBASE] Conexión con la nube restablecida.")
                        self._offline_logged = False
                    self._handle_dispenser_data(session, resp.json() or {})
            except requests.exceptions.RequestException:
                if not self._offline_logged:
                    print("⚠️ [FIREBASE] Sin conexión con Firebase, continuando en modo local/offline...")
                    self._offline_logged = True
                self._stop_event.wait(4.0)
                continue
            except Exception as e:
                print(f"⚠️ [FIREBASE] Excepción en ciclo de escucha: {e}")

            self._stop_event.wait(self.poll_interval)
