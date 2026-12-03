"""
Servidor MCP stdio (`mia-rpi`) para inspeccionar, diagnosticar y probar de forma
segura los pines GPIO, bombas peristálticas, motor L298N y servicio MIA en
Raspberry Pi 5 vía SSH/Tailscale.

IMPORTANTE: Nunca escribir a stdout desde este módulo; stdout pertenece al
transporte JSON-RPC de MCP.
"""

import json
import os
import re
import shlex
import time
import paramiko
from mcp.server.fastmcp import FastMCP

RPI_HOST = os.getenv("RPI_HOST", "100.119.82.86")
RPI_PORT = int(os.getenv("RPI_PORT", "22"))
RPI_USER = os.getenv("RPI_USER", "pi")
RPI_PASSWORD = os.getenv("RPI_PASSWORD", "")
RPI_PROJECT_DIR = os.getenv("RPI_PROJECT_DIR", "/home/pi/proyecto_mia")
RPI_VENV_PYTHON = os.getenv("RPI_VENV_PYTHON", f"{RPI_PROJECT_DIR}/venv/bin/python")

SAFE_GPIO_PINS = {4, 5, 6, 12, 13, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27}
DEFAULT_PUMPS_PINS = {"pump_1": 19, "pump_2": 6, "pump_3": 13, "pump_4": 21}
DEFAULT_MOTOR_PINS = {"in1": 16, "in2": 20, "ena": 0}

mcp = FastMCP("mia-rpi")


def _ssh_exec(cmd: str, timeout: int = 20) -> tuple[int, str, str]:
    """Ejecuta un comando en la Raspberry Pi vía SSH y cierra la conexión."""
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            hostname=RPI_HOST,
            port=RPI_PORT,
            username=RPI_USER,
            password=RPI_PASSWORD or None,
            timeout=10,
            banner_timeout=10,
            auth_timeout=10,
        )
        _, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        exit_code = stdout.channel.recv_exit_status()
        out = stdout.read().decode("utf-8", errors="replace").strip()
        err = stderr.read().decode("utf-8", errors="replace").strip()
        return exit_code, out, err
    finally:
        client.close()


def _run_pi_python(py_code: str, timeout: int = 15) -> tuple[int, str, str]:
    """Ejecuta un bloque Python en el virtualenv de la Pi dentro del directorio del proyecto."""
    cmd = f"cd {shlex.quote(RPI_PROJECT_DIR)} && {shlex.quote(RPI_VENV_PYTHON)} -c {shlex.quote(py_code)}"
    return _ssh_exec(cmd, timeout=timeout)


def _get_busy_gpio_lines(pins: list[int]) -> dict[int, str]:
    """Consulta gpioinfo y devuelve {pin_bcm: consumer} para los pines ocupados."""
    if not pins:
        return {}
    _, out, _ = _ssh_exec("gpioinfo 2>/dev/null || true", timeout=10)
    target = set(pins)
    busy: dict[int, str] = {}
    for m in re.finditer(r'line\s+\d+:\s+"GPIO(\d+)"[^\n]*consumer="([^"]+)"', out):
        pin = int(m.group(1))
        if pin in target:
            busy[pin] = m.group(2)
    return busy


def _check_pins_free_or_error(pins: list[int]) -> str | None:
    """Devuelve un mensaje de bloqueo si alguno de los pines tiene consumidor activo."""
    busy = _get_busy_gpio_lines(pins)
    if not busy:
        return None
    details = ", ".join(f"GPIO {p} (consumer='{c}')" for p, c in sorted(busy.items()))
    return (
        f"Pines GPIO ocupados: {details}. "
        "Probablemente server.py tiene reservados los pines mediante lgpio. "
        "Ejecuta rpi_mia_service('stop') antes de probar pines individualmente."
    )


def _load_pi_pin_config() -> dict:
    """Lee de forma segura la configuración de pines desde ~/proyecto_mia/config.py."""
    py_code = (
        "import json, sys; sys.path.insert(0, '.'); import config; "
        "print(json.dumps({"
        "'PUMPS_PINS': getattr(config, 'PUMPS_PINS', {}), "
        "'GPIO_MOTOR_IN1': getattr(config, 'GPIO_MOTOR_IN1', 16), "
        "'GPIO_MOTOR_IN2': getattr(config, 'GPIO_MOTOR_IN2', 20), "
        "'GPIO_MOTOR_ENA': getattr(config, 'GPIO_MOTOR_ENA', 21), "
        "'GPIO_PIN_BUTTON': getattr(config, 'GPIO_PIN_BUTTON', 26), "
        "'GPIO_LIMIT_SWITCH': getattr(config, 'GPIO_LIMIT_SWITCH', 0), "
        "'GPIO_CUP_SENSOR': getattr(config, 'GPIO_CUP_SENSOR', 0), "
        "'BOMBAS_CONFIG': getattr(config, 'BOMBAS_CONFIG', {}), "
        "'SEGUNDOS_POR_CM': getattr(config, 'SEGUNDOS_POR_CM', 0.08)"
        "}, ensure_ascii=False))"
    )
    code, out, err = _run_pi_python(py_code, timeout=12)
    if code == 0 and out:
        try:
            return json.loads(out.splitlines()[-1])
        except json.JSONDecodeError:
            pass
    return {
        "PUMPS_PINS": DEFAULT_PUMPS_PINS,
        "GPIO_MOTOR_IN1": DEFAULT_MOTOR_PINS["in1"],
        "GPIO_MOTOR_IN2": DEFAULT_MOTOR_PINS["in2"],
        "GPIO_MOTOR_ENA": DEFAULT_MOTOR_PINS["ena"],
        "error": err or f"exit={code}",
    }


def _park_pins_safe(
    cfg: dict | None = None,
    extra_pump_pins: list[int] | None = None,
    extra_motor_pins: list[int] | None = None,
) -> str:
    """Estaciona pines libres en reposo seguro vía pinctrl (bombas=op dh, motor=op dl) sin reservar lgpio."""
    if cfg is None:
        cfg = _load_pi_pin_config()
    pump_pins = [int(p) for p in (cfg.get("PUMPS_PINS") or DEFAULT_PUMPS_PINS).values() if int(p) in SAFE_GPIO_PINS]
    motor_pins = [
        int(cfg.get("GPIO_MOTOR_IN1", DEFAULT_MOTOR_PINS["in1"])),
        int(cfg.get("GPIO_MOTOR_IN2", DEFAULT_MOTOR_PINS["in2"])),
        int(cfg.get("GPIO_MOTOR_ENA", DEFAULT_MOTOR_PINS["ena"])),
    ]
    motor_pins = [p for p in motor_pins if p > 0 and p in SAFE_GPIO_PINS]
    if extra_pump_pins:
        pump_pins.extend(int(p) for p in extra_pump_pins if int(p) > 0 and int(p) in SAFE_GPIO_PINS)
    if extra_motor_pins:
        motor_pins.extend(int(p) for p in extra_motor_pins if int(p) > 0 and int(p) in SAFE_GPIO_PINS)

    pump_pins = sorted(set(pump_pins) - set(motor_pins))
    motor_pins = sorted(set(motor_pins))
    busy = _get_busy_gpio_lines(pump_pins + motor_pins)
    free_pumps = [p for p in pump_pins if p not in busy]
    free_motor = [p for p in motor_pins if p not in busy]

    cmds = []
    if free_pumps:
        cmds.append("pinctrl set " + ",".join(str(p) for p in free_pumps) + " op dh")
    if free_motor:
        cmds.append("pinctrl set " + ",".join(str(p) for p in free_motor) + " op dl")
    if not cmds:
        return f"Sin pines libres para estacionar (ocupados={sorted(busy.keys())})."

    code, out, err = _ssh_exec("; ".join(cmds), timeout=8)
    if code == 0:
        return f"Pines estacionados en reposo seguro (bombas HIGH={free_pumps}, motor LOW={free_motor})."
    return f"Aviso estacionando pines (code={code}): {err or out}"


def _pulse_gpio_pin(pin: int, duration_sec: float, active_low: bool) -> tuple[int, str, str]:
    """Pulsa un pin GPIO BCM mediante gpiozero garantizando off(), close() y estacionado seguro."""
    py_code = (
        "import time\n"
        "from gpiozero import OutputDevice\n"
        f"dev = OutputDevice({pin}, active_high={not active_low!r}, initial_value=False)\n"
        "try:\n"
        "    dev.on()\n"
        f"    time.sleep({duration_sec:.3f})\n"
        "finally:\n"
        "    dev.off()\n"
        "    dev.close()\n"
        f"print('PULSED GPIO {pin} active_low={active_low} dur={duration_sec:.2f}s')\n"
    )
    code, out, err = _run_pi_python(py_code, timeout=int(duration_sec) + 12)
    park_mode = "op dh" if active_low else "op dl"
    _ssh_exec(f"pinctrl set {pin} {park_mode}", timeout=8)
    return code, out, err


@mcp.tool()
def rpi_status() -> str:
    """Devuelve estado general de la Raspberry Pi 5 (host, temperatura, RAM, MIA, Ollama, USB/cámara)."""
    cmd = (
        "echo '=== HOST ==='; hostname; uname -m; "
        "echo '=== TEMP ==='; vcgencmd measure_temp 2>/dev/null || cat /sys/class/thermal/thermal_zone0/temp; "
        "echo '=== MEM ==='; free -h; "
        "echo '=== PROCS_MIA ==='; pgrep -af 'python.*(server|main)\\.py' || echo 'ninguno'; "
        "echo '=== OLLAMA ==='; ollama list 2>/dev/null || echo 'no disponible'; "
        "echo '=== USB ==='; lsusb 2>/dev/null || echo 'no lsusb'; "
        "echo '=== VIDEO ==='; ls /dev/video* 2>/dev/null | head -n 20 || echo 'ninguno'; "
        "echo '=== HTTP_IOT ==='; curl -s --max-time 2 http://127.0.0.1:5000/api/iot/status || echo 'offline'"
    )
    code, out, err = _ssh_exec(cmd, timeout=15)
    return out if code == 0 or out else f"Error SSH (code={code}): {err}"


@mcp.tool()
def rpi_read_gpio() -> str:
    """Lee el estado físico actual de GPIO (pinctrl, gpioinfo), configuración de pines e inventario en la Pi."""
    cmd = (
        "echo '=== PINCTRL (GPIO 2-27) ==='; pinctrl get 2-27 2>&1 || raspi-gpio get 2-27 2>&1; "
        "echo '=== GPIOINFO EN USO ==='; (gpioinfo 2>/dev/null | grep -E 'consumer=' || echo 'ninguna linea reservada'); "
        f"echo '=== INVENTARIO ==='; cat {shlex.quote(RPI_PROJECT_DIR)}/inventario.json 2>/dev/null || echo 'no encontrado'"
    )
    code, out, err = _ssh_exec(cmd, timeout=15)
    cfg = _load_pi_pin_config()
    cfg_pretty = json.dumps(cfg, ensure_ascii=False, indent=2)
    header = f"=== CONFIG.PY EN PI ===\n{cfg_pretty}\n\n"
    return header + (out if code == 0 or out else f"Error SSH (code={code}): {err}")


@mcp.tool()
def rpi_probe_pin(gpio_bcm: int, duration_sec: float = 0.4, active_low: bool = True) -> str:
    """Pulsa un pin GPIO BCM seguro por un breve instante para identificar físicamente qué relé/bomba activa."""
    if gpio_bcm not in SAFE_GPIO_PINS:
        return f"Pin GPIO {gpio_bcm} rechazado. Pines BCM permitidos: {sorted(SAFE_GPIO_PINS)}."

    dur = max(0.1, min(float(duration_sec), 3.0))
    busy_msg = _check_pins_free_or_error([gpio_bcm])
    if busy_msg:
        return busy_msg

    code, out, err = _pulse_gpio_pin(gpio_bcm, dur, active_low)
    if code == 0:
        return f"OK: {out}"
    return f"Error al pulsar GPIO {gpio_bcm} (code={code}): {err or out}"


@mcp.tool()
def rpi_test_pump(pump: str, duration_sec: float = 0.6, active_low: bool = True) -> str:
    """Activa una bomba ('pump_1'..'pump_4', '1'..'4' o pin BCM) durante duration_sec (0.1..5.0s)."""
    cfg = _load_pi_pin_config()
    pumps_map = cfg.get("PUMPS_PINS") or DEFAULT_PUMPS_PINS
    raw = (pump or "").strip().lower()

    if raw in pumps_map:
        pin = int(pumps_map[raw])
        label = raw
    elif raw in {"1", "2", "3", "4"} and f"pump_{raw}" in pumps_map:
        label = f"pump_{raw}"
        pin = int(pumps_map[label])
    elif raw.isdigit():
        pin = int(raw)
        label = f"GPIO_{pin}"
    else:
        return f"Bomba '{pump}' desconocida. Opciones válidas: {list(pumps_map.keys())} o número BCM."

    if pin not in SAFE_GPIO_PINS:
        return f"Pin GPIO {pin} fuera de lista segura: {sorted(SAFE_GPIO_PINS)}."

    dur = max(0.1, min(float(duration_sec), 5.0))
    busy_msg = _check_pins_free_or_error([pin])
    if busy_msg:
        return busy_msg

    code, out, err = _pulse_gpio_pin(pin, dur, active_low)
    if code == 0:
        return f"OK ({label} -> GPIO {pin}): {out}"
    return f"Error en bomba {label} GPIO {pin} (code={code}): {err or out}"


@mcp.tool()
def rpi_test_motor(
    direction: str = "forward",
    duration_sec: float = 0.5,
    speed: float = 0.8,
    in1: int = 0,
    in2: int = 0,
    ena: int = 0,
) -> str:
    """Mueve el motor DC del riel (L298N) en 'forward' o 'backward' por 0.1..3.0s y lo detiene en finally."""
    dir_clean = (direction or "").strip().lower()
    if dir_clean not in ("forward", "backward"):
        return "Dirección inválida. Usa 'forward' o 'backward'."

    dur = max(0.1, min(float(duration_sec), 3.0))
    spd = max(0.2, min(float(speed), 1.0))

    cfg = _load_pi_pin_config()
    p_in1 = int(in1) if int(in1) > 0 else int(cfg.get("GPIO_MOTOR_IN1", DEFAULT_MOTOR_PINS["in1"]))
    p_in2 = int(in2) if int(in2) > 0 else int(cfg.get("GPIO_MOTOR_IN2", DEFAULT_MOTOR_PINS["in2"]))
    p_ena = int(ena) if int(ena) > 0 else int(cfg.get("GPIO_MOTOR_ENA", DEFAULT_MOTOR_PINS["ena"]))

    pins = [p_in1, p_in2] + ([p_ena] if p_ena > 0 else [])
    if len(set(pins)) != len(pins):
        return f"Los pines IN1={p_in1}, IN2={p_in2}, ENA={p_ena} deben ser distintos."
    for p in pins:
        if p not in SAFE_GPIO_PINS:
            return f"Pin GPIO {p} fuera de lista segura: {sorted(SAFE_GPIO_PINS)}."

    busy_msg = _check_pins_free_or_error(pins)
    if busy_msg:
        return busy_msg

    # Misma polaridad que robot_control.py: forward -> in1=off, in2=on; backward -> in1=on, in2=off
    in1_val = dir_clean == "backward"
    in2_val = dir_clean == "forward"
    if p_ena > 0:
        py_code = (
            "import time\n"
            "from gpiozero import OutputDevice, PWMOutputDevice\n"
            f"in1 = OutputDevice({p_in1}, initial_value=False)\n"
            f"in2 = OutputDevice({p_in2}, initial_value=False)\n"
            f"ena = PWMOutputDevice({p_ena}, initial_value=0, frequency=1000)\n"
            "try:\n"
            f"    in1.on() if {in1_val!r} else in1.off()\n"
            f"    in2.on() if {in2_val!r} else in2.off()\n"
            f"    ena.value = {spd:.2f}\n"
            f"    time.sleep({dur:.3f})\n"
            "finally:\n"
            "    ena.value = 0\n"
            "    in1.off()\n"
            "    in2.off()\n"
            "    ena.close()\n"
            "    in1.close()\n"
            "    in2.close()\n"
            f"print('MOTOR {dir_clean} IN1={p_in1} IN2={p_in2} ENA={p_ena} spd={spd:.2f} dur={dur:.2f}s')\n"
        )
    else:
        py_code = (
            "import time\n"
            "from gpiozero import OutputDevice\n"
            f"in1 = OutputDevice({p_in1}, initial_value=False)\n"
            f"in2 = OutputDevice({p_in2}, initial_value=False)\n"
            "try:\n"
            f"    in1.on() if {in1_val!r} else in1.off()\n"
            f"    in2.on() if {in2_val!r} else in2.off()\n"
            f"    time.sleep({dur:.3f})\n"
            "finally:\n"
            "    in1.off()\n"
            "    in2.off()\n"
            "    in1.close()\n"
            "    in2.close()\n"
            f"print('MOTOR {dir_clean} IN1={p_in1} IN2={p_in2} ENA=jumper dur={dur:.2f}s')\n"
        )
    code, out, err = _run_pi_python(py_code, timeout=int(dur) + 12)
    park_msg = _park_pins_safe(cfg=cfg, extra_motor_pins=pins)
    if code == 0:
        return f"OK: {out} | {park_msg}"
    return f"Error al probar motor (code={code}): {err or out} | {park_msg}"


@mcp.tool()
def rpi_emergency_stop() -> str:
    """Detiene motor y todas las bombas: vía API IoT si server.py corre, o por GPIO directo si están libres."""
    # Si MIA está en ejecución, invocar parada de emergencia vía HTTP local
    estop_py = (
        "import os, json, urllib.request\n"
        "token = ''\n"
        "if os.path.exists('.env'):\n"
        "    for line in open('.env', encoding='utf-8'):\n"
        "        s = line.strip()\n"
        "        if s.startswith('MIA_API_TOKEN='):\n"
        "            token = s.split('=', 1)[1].strip().strip('\"').strip(\"'\")\n"
        "headers = {'Content-Type': 'application/json'}\n"
        "if token:\n"
        "    headers['Authorization'] = f'Bearer {token}'\n"
        "req = urllib.request.Request(\n"
        "    'http://127.0.0.1:5000/api/iot/telemetry',\n"
        "    data=json.dumps({'emergency': True}).encode('utf-8'),\n"
        "    headers=headers,\n"
        "    method='POST',\n"
        ")\n"
        "with urllib.request.urlopen(req, timeout=3) as resp:\n"
        "    print(f'HTTP:{resp.status}', resp.read().decode('utf-8', errors='replace'))\n"
    )
    code_http, http_out, _ = _run_pi_python(estop_py, timeout=8)
    if code_http == 0 and http_out.startswith("HTTP:200"):
        return f"Parada de emergencia ejecutada vía API de server.py: {http_out}"

    cfg = _load_pi_pin_config()
    pumps_pins = list((cfg.get("PUMPS_PINS") or DEFAULT_PUMPS_PINS).values())
    motor_pins = [
        p for p in (
            int(cfg.get("GPIO_MOTOR_IN1", DEFAULT_MOTOR_PINS["in1"])),
            int(cfg.get("GPIO_MOTOR_IN2", DEFAULT_MOTOR_PINS["in2"])),
            int(cfg.get("GPIO_MOTOR_ENA", DEFAULT_MOTOR_PINS["ena"])),
        )
        if p > 0 and p in SAFE_GPIO_PINS
    ]
    all_pins = sorted(set(int(p) for p in pumps_pins + motor_pins if int(p) > 0 and int(p) in SAFE_GPIO_PINS))
    busy = _get_busy_gpio_lines(all_pins)
    free_pumps = [int(p) for p in pumps_pins if int(p) > 0 and int(p) not in busy and int(p) in SAFE_GPIO_PINS]
    free_motor = [int(p) for p in motor_pins if int(p) > 0 and int(p) not in busy]

    results = []
    if free_pumps or free_motor:
        py_code = (
            "from gpiozero import OutputDevice; "
            f"pumps = {[int(p) for p in free_pumps]!r}; "
            f"motor = {[int(p) for p in free_motor]!r}; "
            "devs = [OutputDevice(p, active_high=False, initial_value=False) for p in pumps] + "
            "[OutputDevice(p, active_high=True, initial_value=False) for p in motor]; "
            "[d.close() for d in devs]; "
            "print(f'OFF_DIRECTO pumps={pumps} motor={motor}')"
        )
        code, out, err = _run_pi_python(py_code, timeout=10)
        park_msg = _park_pins_safe(cfg=cfg)
        results.append(f"{out} | {park_msg}" if code == 0 else f"GPIO direct error: {err} | {park_msg}")

    if busy:
        results.append(
            f"Pines aún reservados por {set(busy.values())}: {sorted(busy.keys())}. "
            "Usa rpi_mia_service('stop') si server.py no respondió HTTP."
        )
    return " | ".join(results) if results else "Sin acciones requeridas."


@mcp.tool()
def rpi_mia_service(action: str = "status") -> str:
    """Controla el proceso server.py de MIA en la Pi: 'status', 'stop', 'start', 'restart' o 'logs'."""
    act = (action or "status").strip().lower()
    if act not in ("status", "stop", "start", "restart", "logs"):
        return "Acción inválida. Usa 'status', 'stop', 'start', 'restart' o 'logs'."

    if act == "status":
        _, out, _ = _ssh_exec(
            "pgrep -af 'python.*(server|main)\\.py' || echo 'Sin proceso MIA activo'; "
            "curl -s --max-time 2 http://127.0.0.1:5000/api/iot/status || true",
            timeout=10,
        )
        return out

    if act == "logs":
        _, out, _ = _ssh_exec(
            f"tail -n 60 {shlex.quote(RPI_PROJECT_DIR)}/mia.log 2>/dev/null || echo 'No existe mia.log aún'",
            timeout=10,
        )
        return out

    if act in ("stop", "restart"):
        _ssh_exec("pkill -TERM -f 'python.*(server|main)\\.py' 2>/dev/null || true", timeout=10)
        for _ in range(6):
            _, pids, _ = _ssh_exec("pgrep -f 'python.*(server|main)\\.py' || true", timeout=8)
            if not pids:
                break
            time.sleep(0.5)
        if act == "stop":
            busy = _get_busy_gpio_lines(sorted(SAFE_GPIO_PINS))
            park_msg = _park_pins_safe()
            return (
                "server.py detenido. "
                + (f"Pines aún ocupados: {busy}. " if busy else "Todos los pines GPIO quedaron libres. ")
                + park_msg
            )

    start_cmd = (
        f"cd {shlex.quote(RPI_PROJECT_DIR)} && "
        f"nohup {shlex.quote(RPI_VENV_PYTHON)} -u server.py > mia.log 2>&1 < /dev/null &"
    )
    _ssh_exec(start_cmd, timeout=10)
    time.sleep(2.0)
    _, status_out, _ = _ssh_exec(
        "pgrep -af 'python.*server\\.py' || echo 'No arrancó'; "
        f"tail -n 15 {shlex.quote(RPI_PROJECT_DIR)}/mia.log 2>/dev/null || true",
        timeout=10,
    )
    return status_out


@mcp.tool()
def rpi_run_ssh(command: str, timeout_sec: int = 20) -> str:
    """Ejecuta un comando shell en la Raspberry Pi vía SSH (timeout 1..60s)."""
    t = max(1, min(int(timeout_sec), 60))
    code, out, err = _ssh_exec(command, timeout=t)
    parts = [f"exit_code={code}"]
    if out:
        parts.append(f"STDOUT:\n{out}")
    if err:
        parts.append(f"STDERR:\n{err}")
    combined = "\n".join(parts)
    if len(combined) > 12000:
        return combined[:12000] + "\n...[salida truncada a 12000 caracteres]"
    return combined


if __name__ == "__main__":
    mcp.run(transport="stdio")
