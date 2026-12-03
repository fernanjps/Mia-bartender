"""Prueba manual aislada del motor DC L298N usando el mapa real de config.py.
Solo se ejecuta de forma explícita (python test_motor.py); importar este archivo NO toca GPIO.
"""

import time
from config import GPIO_MOTOR_IN1, GPIO_MOTOR_IN2


def run_motor_test():
    from gpiozero import OutputDevice

    print("Iniciando prueba manual del motor DC con L298N...")
    print(f" - IN1: GPIO {GPIO_MOTOR_IN1}")
    print(f" - IN2: GPIO {GPIO_MOTOR_IN2}")
    print(" - ENA: jumper físico 5V en L298N")

    in1 = OutputDevice(GPIO_MOTOR_IN1, initial_value=False)
    in2 = OutputDevice(GPIO_MOTOR_IN2, initial_value=False)
    try:
        print("\nGirando ADELANTE por 1.5 segundos...")
        in1.off()
        in2.on()
        time.sleep(1.5)

        print("Deteniendo...")
        in1.off()
        in2.off()
        time.sleep(1.0)

        print("Girando ATRÁS por 1.5 segundos...")
        in1.on()
        in2.off()
        time.sleep(1.5)
    finally:
        in1.off()
        in2.off()
        in1.close()
        in2.close()
        print("Prueba finalizada. Pines liberados.")


if __name__ == "__main__":
    run_motor_test()
