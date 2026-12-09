"""
MIA - Herramienta manual e interactiva de calibración en Raspberry Pi 5.

Usos directos por consola (en la Pi, con server.py detenido):
  1) Menú interactivo completo:
     ~/proyecto_mia/venv/bin/python calibrar_robot.py
  2) Barrido en seco 1 -> 2 -> 3 -> 4 -> 0 (cero líquido):
     ~/proyecto_mia/venv/bin/python calibrar_robot.py barrido
  3) Secuencia aleatoria en seco (ej. 2 -> 4 -> 2 -> 1 -> 0):
     ~/proyecto_mia/venv/bin/python calibrar_robot.py mezcla 2 4 2 1
  4) Probar una bomba individual por N segundos:
     ~/proyecto_mia/venv/bin/python calibrar_robot.py bomba 1 5.0
  5) Probar una de las 4 bebidas mapeadas en seco (1..4):
     ~/proyecto_mia/venv/bin/python calibrar_robot.py bebida 1
"""

import os
import re
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

import config
from robot_control import RobotControl

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.py")


def _park_safe_pins():
    """Estaciona relés de bombas en HIGH (apagados) y motor en LOW si pinctrl está disponible."""
    cmds = [
        ["pinctrl", "set", "5,6,13,19,21,26", "op", "dh"],
        ["pinctrl", "set", "16,20", "op", "dl"],
    ]
    for cmd in cmds:
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        except Exception:
            pass


def _save_dict_to_config(var_name, values_dict, ordered_keys, config_path=DEFAULT_CONFIG_PATH):
    """Actualiza de forma atómica un diccionario numérico dentro de config.py."""
    with open(config_path, "r", encoding="utf-8") as f:
        text = f.read()

    block_re = re.compile(rf"({re.escape(var_name)}\s*=\s*\{{)(.*?)(\}})", re.DOTALL)
    m = block_re.search(text)
    if not m:
        raise ValueError(f"No se encontró el bloque {var_name} en config.py")

    block_body = m.group(2)
    for key in ordered_keys:
        if key not in values_dict:
            continue
        new_val = f"{float(values_dict[key]):.2f}".rstrip("0").rstrip(".")
        if "." not in new_val:
            new_val += ".0"
        line_re = re.compile(rf'("{re.escape(key)}"\s*:\s*)([0-9]+(?:\.[0-9]+)?)')
        block_body, count = line_re.subn(rf"\g<1>{new_val}", block_body, count=1)
        if count == 0:
            raise ValueError(f"No se encontró la clave '{key}' en {var_name}")

    new_text = text[: m.start(2)] + block_body + text[m.end(2) :]
    tmp_path = f"{config_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(new_text)
    os.replace(tmp_path, config_path)
    return True


def _save_motor_times_to_config(times_dict, config_path=DEFAULT_CONFIG_PATH):
    """Actualiza de forma atómica los segundos de BOMBAS_TIEMPO_MOTOR_SEG dentro de config.py."""
    return _save_dict_to_config(
        "BOMBAS_TIEMPO_MOTOR_SEG",
        times_dict,
        [f"pump_{i}" for i in range(1, 5)],
        config_path=config_path,
    )


def _save_motor_tramos_to_config(tramos_dict, config_path=DEFAULT_CONFIG_PATH):
    """Actualiza de forma atómica los tramos de MOTOR_TRAMOS_SEG dentro de config.py."""
    return _save_dict_to_config(
        "MOTOR_TRAMOS_SEG",
        tramos_dict,
        ["1_2", "2_3", "3_4"],
        config_path=config_path,
    )


def _save_scalar_to_config(var_name, value, config_path=DEFAULT_CONFIG_PATH):
    """Actualiza de forma atómica una constante numérica dentro de config.py."""
    with open(config_path, "r", encoding="utf-8") as f:
        text = f.read()

    new_val = f"{max(0.0, float(value)):.2f}"
    line_re = re.compile(rf"({re.escape(var_name)}\s*=\s*)([0-9]+(?:\.[0-9]+)?)")
    new_text, count = line_re.subn(rf"\g<1>{new_val}", text, count=1)
    if count == 0:
        raise ValueError(f"No se encontró {var_name} en config.py")

    tmp_path = f"{config_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(new_text)
    os.replace(tmp_path, config_path)
    return True


def _save_motor_arranque_to_config(arranque_seg, config_path=DEFAULT_CONFIG_PATH):
    """Actualiza de forma atómica MOTOR_ARRANQUE_SEG dentro de config.py."""
    return _save_scalar_to_config("MOTOR_ARRANQUE_SEG", arranque_seg, config_path=config_path)


def _save_motor_retroceso_to_config(factor_ret, config_path=DEFAULT_CONFIG_PATH):
    """Actualiza de forma atómica MOTOR_FACTOR_RETROCESO dentro de config.py."""
    return _save_scalar_to_config("MOTOR_FACTOR_RETROCESO", factor_ret, config_path=config_path)


def _print_times(times_map, arranque_seg=None, factor_retroceso=None, tramos_map=None):
    arr = float(getattr(config, "MOTOR_ARRANQUE_SEG", 0.0) if arranque_seg is None else arranque_seg)
    ret = float(getattr(config, "MOTOR_FACTOR_RETROCESO", 1.0) if factor_retroceso is None else factor_retroceso)
    tramos = getattr(config, "MOTOR_TRAMOS_SEG", {}) if tramos_map is None else tramos_map
    print("\n--- Tiempos actuales en BOMBAS_TIEMPO_MOTOR_SEG (con peso) ---")
    for idx in range(1, 5):
        key = f"pump_{idx}"
        ing = config.BOMBAS_CONFIG.get(key, {}).get("ingrediente", key)
        pin = config.PUMPS_PINS.get(key, "?")
        t_val = float(times_map.get(key, 0.0))
        print(f"  Pico {idx} ({key} | GPIO {pin} | {ing}): {t_val:.2f}s desde 0")
    t12 = float(tramos.get("1_2", 0.0))
    t23 = float(tramos.get("2_3", 0.0))
    t34 = float(tramos.get("3_4", 0.0))
    print(f"  Tramos entre bombas (MOTOR_TRAMOS_SEG): 1->2={t12:.2f}s | 2->3={t23:.2f}s | 3->4={t34:.2f}s")
    print(f"  Compensación arranque (MOTOR_ARRANQUE_SEG): {arr:.2f}s por parada")
    print(f"  Factor de retroceso (MOTOR_FACTOR_RETROCESO): {ret:.2f}x")
    print("--------------------------------------------------------------")


def run_sequence(rc, station_ids, pause_sec=3.0, times_map=None):
    """Recorre en seco una secuencia de picos [1..4] y regresa al punto 0."""
    times = times_map or dict(config.BOMBAS_TIEMPO_MOTOR_SEG)
    valid_ids = [int(s) for s in station_ids if 1 <= int(s) <= 4]
    if not valid_ids:
        print("❌ Debes indicar estaciones válidas entre 1 y 4.")
        return False

    print(f"\n🚆 Iniciando recorrido EN SECO: {' -> '.join(str(x) for x in valid_ids)} -> 0 (pausa={pause_sec:.1f}s)")
    try:
        for step_idx, st in enumerate(valid_ids, 1):
            key = f"pump_{st}"
            t_sec = float(times[key])
            cm = config.BOMBAS_CONFIG.get(key, {}).get("cm", 0)
            ing = config.BOMBAS_CONFIG.get(key, {}).get("ingrediente", key)
            print(f"\n📌 [{step_idx}/{len(valid_ids)}] Yendo a Pico {st} ({ing}) -> {t_sec:.2f}s acum.")
            rc.mover_motor(cm, target_sec=t_sec)
            print(f"⏸️  Estacionado {pause_sec:.1f}s en Pico {st} (observa alineación del vaso)...")
            time.sleep(pause_sec)

        print("\n🏠 Regresando carro al punto 0 (0.00s)...")
        rc.mover_motor(0, target_sec=0.0)
        print("✅ Recorrido en seco completado.")
        return True
    except KeyboardInterrupt:
        print("\n🛑 Interrumpido por usuario. Deteniendo motor...")
        rc.emergency_stop()
        return False


def run_manual_jog(rc, times_map, config_path=DEFAULT_CONFIG_PATH):
    """Ajuste fino interactivo (+0.1 / -0.1) y guardado directo g1..g4 en config.py."""
    print("\n🔧 MODO AJUSTE FINO PASO A PASO (SIN AGUA)")
    print("   Comandos:")
    print("     +0.2 o -0.1  -> Mover derecha (+) o izquierda (-) esos segundos (máx ±4.0s)")
    print("     g1..g4       -> Guardar la posición actual en config.py para Pico 1..4")
    print("     arranque X   -> Fijar compensación de arranque (ej. arranque 0.08) en config.py")
    print("     retroceso X  -> Fijar factor de retroceso (ej. retroceso 0.84) en config.py")
    print("     0            -> Regresar al origen 0.00s")
    print("     home         -> Toque suave 0.4s a la izquierda y reiniciar contador a 0.00s")
    print("     salir        -> Volver al menú principal")

    while True:
        try:
            raw = input(f"\n[Posición actual: {rc.current_time_sec:.2f}s] > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break

        if not raw:
            continue
        if raw in ("salir", "q", "exit"):
            break
        if raw in ("0", "home"):
            rc.homing_tope_y_despegue()
            continue
        if raw in ("g1", "g2", "g3", "g4"):
            idx = int(raw[1])
            key = f"pump_{idx}"
            val = round(rc.current_time_sec, 2)
            times_map[key] = val
            config.BOMBAS_TIEMPO_MOTOR_SEG[key] = val
            _save_motor_times_to_config(times_map, config_path=config_path)
            # Recalcular y guardar MOTOR_TRAMOS_SEG automáticamente para mantener sincronía 1->2->3->4
            for k in (1, 2, 3):
                t_a = float(times_map.get(f"pump_{k}", 0.0) or 0.0)
                t_b = float(times_map.get(f"pump_{k + 1}", 0.0) or 0.0)
                diff = round(t_b - t_a, 2)
                if diff > 0.0:
                    t_key = f"{k}_{k + 1}"
                    rc.motor_tramos_seg[t_key] = diff
                    config.MOTOR_TRAMOS_SEG[t_key] = diff
            _save_motor_tramos_to_config(rc.motor_tramos_seg, config_path=config_path)
            print(f"💾 Guardado Pico {idx} ({key}) = {val:.2f}s y tramos sincronizados en {config_path}")
            continue
        if raw.startswith("arranque"):
            parts = raw.split()
            if len(parts) != 2:
                print("⚠️ Uso: arranque 0.15 (rango 0.00 a 0.40)")
                continue
            try:
                val = round(max(0.0, min(float(parts[1]), 0.4)), 2)
            except ValueError:
                print("⚠️ Valor inválido. Ejemplo: arranque 0.15")
                continue
            rc.motor_arranque_seg = val
            config.MOTOR_ARRANQUE_SEG = val
            _save_motor_arranque_to_config(val, config_path=config_path)
            print(f"💾 Guardado MOTOR_ARRANQUE_SEG = {val:.2f}s en {config_path}")
            continue
        if raw.startswith("retroceso"):
            parts = raw.split()
            if len(parts) != 2:
                print("⚠️ Uso: retroceso 0.84 (rango 0.50 a 1.20)")
                continue
            try:
                val = round(max(0.5, min(float(parts[1]), 1.2)), 2)
            except ValueError:
                print("⚠️ Valor inválido. Ejemplo: retroceso 0.84")
                continue
            rc.motor_factor_retroceso = val
            config.MOTOR_FACTOR_RETROCESO = val
            _save_motor_retroceso_to_config(val, config_path=config_path)
            print(f"💾 Guardado MOTOR_FACTOR_RETROCESO = {val:.2f}x en {config_path}")
            continue

        try:
            delta = float(raw)
        except ValueError:
            print("⚠️ Comando no reconocido. Usa +0.2, -0.1, g1..g4, arranque 0.08, retroceso 0.84, 0, home o salir.")
            continue

        delta = max(-4.0, min(delta, 4.0))
        # Compensación de arranque desactivada: movimiento en segundos puros desde origen 0.00s
        # Si piden negativo más allá de 0.00s, mover físicamente a la izquierda para rescatar desde cualquier punto
        if delta < 0 and (rc.current_time_sec + delta) < 0:
            rc.mover_izquierda_manual(abs(delta))
        else:
            new_t = round(max(0.0, rc.current_time_sec + delta), 2)
            est_cm = round(new_t / max(0.01, float(config.SEGUNDOS_POR_CM)), 1)
            rc.mover_motor(est_cm, target_sec=new_t)


def run_pump_test(rc, pump_num, seconds):
    """Activa una bomba individual (1..4) durante seconds (0.1..15.0s) y garantiza apagarla."""
    if pump_num not in (1, 2, 3, 4):
        print("❌ Número de bomba inválido (usa 1, 2, 3 o 4).")
        return False

    dur = max(0.1, min(float(seconds), 15.0))
    key = f"pump_{pump_num}"
    pin = config.PUMPS_PINS.get(key, "?")
    ing = config.BOMBAS_CONFIG.get(key, {}).get("ingrediente", key)
    print(f"\n💧 Probando Bomba {pump_num} ({key} | GPIO {pin} | {ing}) durante {dur:.2f}s...")

    if rc.hardware_active and key in rc.pumps:
        dev = rc.pumps[key]
        try:
            dev.on()
            time.sleep(dur)
        finally:
            dev.off()
            print(f"✅ Bomba {pump_num} (GPIO {pin}) apagada.")
    else:
        time.sleep(min(dur, 1.0))
        print(f"💻 [SIMULADO] Bomba {pump_num} ({dur:.2f}s) completada.")
    return True


def run_drink_dry_test(rc, drink_index, pause_sec=3.0, times_map=None):
    """Recorre en seco (cero líquido) los picos mapeados de una de las 4 bebidas en orden 1 -> 4."""
    drinks = list(config.RECETAS_COCTELES.keys())
    if not (1 <= int(drink_index) <= len(drinks)):
        print(f"❌ Número de bebida inválido (usa 1 a {len(drinks)}).")
        return False

    drink_name = drinks[int(drink_index) - 1]
    steps = rc._resolve_steps_for_drink(drink_name)
    if not steps:
        print(f"❌ No se encontraron pasos mapeados para '{drink_name}'.")
        return False

    times = times_map or dict(config.BOMBAS_TIEMPO_MOTOR_SEG)
    print(f"\n🍹 Bebida {drink_index}: {drink_name} ({len(steps)} estaciones en avance 1 -> 4)")
    station_ids = []
    for s in steps:
        pkey = s["pump"]
        st_num = int(pkey.split("_")[1])
        station_ids.append(st_num)
        ing = config.BOMBAS_CONFIG.get(pkey, {}).get("ingrediente", pkey)
        t_val = float(times.get(pkey, 0.0))
        print(f"   • Pico {st_num} ({pkey} | {ing}): {s['amount_ml']} mL -> {t_val:.2f}s acum.")

    return run_sequence(rc, station_ids, pause_sec=pause_sec, times_map=times)


def run_interactive_menu(rc, times_map, config_path=DEFAULT_CONFIG_PATH):
    while True:
        _print_times(
            times_map,
            arranque_seg=rc.motor_arranque_seg,
            factor_retroceso=rc.motor_factor_retroceso,
            tramos_map=rc.motor_tramos_seg,
        )
        print("1) Barrido completo en seco (1 -> 2 -> 3 -> 4 -> 0)")
        print("2) Mezcla aleatoria en seco (ej. 2 -> 4 -> 2 -> 1 -> 0)")
        print("3) Ajuste fino paso a paso (+0.1 / -0.1 y guardar g1..g4)")
        print("4) Probar bomba individual por segundos (agua)")
        print("5) Ver tiempos actuales")
        print("6) Ajustar compensación de arranque (MOTOR_ARRANQUE_SEG)")
        print("7) Ajustar factor de retroceso (MOTOR_FACTOR_RETROCESO)")
        print("8) Probar una de las 4 bebidas mapeadas en seco")
        print("9) Ajustar tramos entre bombas (1->2, 2->3, 3->4)")
        print("0) Regresar carro al origen (0.00s)")
        print("q) Salir")
        try:
            op = input("\nElige opción: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break

        if op in ("q", "salir", "exit"):
            break
        elif op == "1":
            run_sequence(rc, [1, 2, 3, 4], pause_sec=3.0, times_map=times_map)
        elif op == "2":
            raw_seq = input("Secuencia [Enter = 2 4 2 1]: ").strip()
            parts = raw_seq.split() if raw_seq else ["2", "4", "2", "1"]
            try:
                seq = [int(p) for p in parts]
                run_sequence(rc, seq, pause_sec=3.0, times_map=times_map)
            except ValueError:
                print("⚠️ Ingresa solo números del 1 al 4 separados por espacio.")
        elif op == "3":
            run_manual_jog(rc, times_map, config_path=config_path)
        elif op == "4":
            try:
                p_num = int(input("Número de bomba (1-4): ").strip())
                secs = float(input("Segundos de activación (0.1 - 15.0): ").strip())
                run_pump_test(rc, p_num, secs)
            except ValueError:
                print("⚠️ Valores inválidos.")
        elif op == "5":
            _print_times(
                times_map,
                arranque_seg=rc.motor_arranque_seg,
                factor_retroceso=rc.motor_factor_retroceso,
                tramos_map=rc.motor_tramos_seg,
            )
        elif op == "6":
            try:
                actual = float(getattr(rc, "motor_arranque_seg", 0.0) or 0.0)
                val = float(input(f"Compensación arranque en seg [actual {actual:.2f}, rango 0.00 - 0.40]: ").strip())
                val = round(max(0.0, min(val, 0.4)), 2)
                rc.motor_arranque_seg = val
                config.MOTOR_ARRANQUE_SEG = val
                _save_motor_arranque_to_config(val, config_path=config_path)
                print(f"💾 Guardado MOTOR_ARRANQUE_SEG = {val:.2f}s en {config_path}")
            except ValueError:
                print("⚠️ Valor inválido. Ejemplo: 0.08")
        elif op == "7":
            try:
                actual = float(getattr(rc, "motor_factor_retroceso", 1.0) or 1.0)
                val = float(input(f"Factor de retroceso [actual {actual:.2f}, rango 0.50 - 1.20]: ").strip())
                val = round(max(0.5, min(val, 1.2)), 2)
                rc.motor_factor_retroceso = val
                config.MOTOR_FACTOR_RETROCESO = val
                _save_motor_retroceso_to_config(val, config_path=config_path)
                print(f"💾 Guardado MOTOR_FACTOR_RETROCESO = {val:.2f}x en {config_path}")
            except ValueError:
                print("⚠️ Valor inválido. Ejemplo: 0.84")
        elif op == "8":
            drinks = list(config.RECETAS_COCTELES.keys())
            print("\nBebidas mapeadas:")
            for idx, name in enumerate(drinks, 1):
                print(f"  {idx}) {name}")
            try:
                d_num = int(input(f"Elige bebida (1-{len(drinks)}): ").strip())
                run_drink_dry_test(rc, d_num, pause_sec=3.0, times_map=times_map)
            except ValueError:
                print("⚠️ Valor inválido. Ingresa un número del 1 al 4.")
        elif op == "9":
            print("\nTramos actuales:")
            print(f"  1) 1 -> 2 = {rc.motor_tramos_seg.get('1_2', 0.0):.2f}s")
            print(f"  2) 2 -> 3 = {rc.motor_tramos_seg.get('2_3', 0.0):.2f}s")
            print(f"  3) 3 -> 4 = {rc.motor_tramos_seg.get('3_4', 0.0):.2f}s")
            try:
                t_idx = int(input("Elige tramo (1, 2 o 3): ").strip())
                t_key = {1: "1_2", 2: "2_3", 3: "3_4"}.get(t_idx)
                if not t_key:
                    print("⚠️ Tramo inválido (usa 1, 2 o 3).")
                else:
                    val = float(input(f"Segundos para tramo {t_key.replace('_', '->')} [actual {rc.motor_tramos_seg.get(t_key, 0.0):.2f}]: ").strip())
                    val = round(max(0.1, min(val, 4.0)), 2)
                    rc.motor_tramos_seg[t_key] = val
                    config.MOTOR_TRAMOS_SEG[t_key] = val
                    _save_motor_tramos_to_config(rc.motor_tramos_seg, config_path=config_path)
                    print(f"💾 Guardado MOTOR_TRAMOS_SEG['{t_key}'] = {val:.2f}s en {config_path}")
            except ValueError:
                print("⚠️ Valor inválido. Ejemplo: 0.65")
        elif op == "0":
            rc.homing_tope_y_despegue()


def main():
    args = sys.argv[1:]
    times_map = dict(config.BOMBAS_TIEMPO_MOTOR_SEG)
    rc = RobotControl()
    if not rc.hardware_active and os.path.exists("/dev/gpiochip0"):
        print("⚠️ [AVISO] GPIO ocupado o sin acceso: si server.py está corriendo, detenlo antes con: pkill -f server.py")

    try:
        if not args:
            run_interactive_menu(rc, times_map)
        elif args[0] == "barrido":
            pause = float(args[1]) if len(args) > 1 else 3.0
            run_sequence(rc, [1, 2, 3, 4], pause_sec=pause, times_map=times_map)
        elif args[0] == "mezcla":
            seq = [int(x) for x in args[1:]] if len(args) > 1 else [2, 4, 2, 1]
            run_sequence(rc, seq, pause_sec=3.0, times_map=times_map)
        elif args[0] == "bomba" and len(args) >= 3:
            run_pump_test(rc, int(args[1]), float(args[2]))
        elif args[0] == "bebida" and len(args) >= 2:
            pause = float(args[2]) if len(args) > 2 else 3.0
            run_drink_dry_test(rc, int(args[1]), pause_sec=pause, times_map=times_map)
        else:
            print(__doc__)
            sys.exit(1)
    finally:
        rc.cleanup()
        _park_safe_pins()


if __name__ == "__main__":
    main()
