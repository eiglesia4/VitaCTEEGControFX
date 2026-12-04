#!/usr/bin/env python3
"""Prueba el estimulador Prisma ELA por el puerto serie, fuera de la aplicación.

Solo usa la biblioteca estándar (termios), así que no hace falta instalar pyserial.

Uso:
  scripts/prisma.py [opciones] COMANDO [COMANDO ...]   envía los comandos, uno tras otro
  scripts/prisma.py [opciones] -i                      modo interactivo: escribe un comando
                                                       por línea, Ctrl-D para salir

Opciones:
  -p PUERTO     puerto serie (por defecto /dev/cu.usbmodemE8C6EE243)
  -b BAUDIOS    velocidad (por defecto 9600)
  -t TERM       terminador: crlf (defecto), lf, cr, none
  -w SEG        espera tras abrir el puerto, por si la placa se reinicia (defecto 2)
  -g SEG        espera entre comandos (defecto 3)
  -l SEG        tiempo escuchando la respuesta tras cada comando (defecto 1)
  -r            tras un ACK, esperar al Ready antes de mandar el siguiente

Todo lo que llega del Prisma se imprime en texto y en hexadecimal: el firmware
supuestamente no contesta nada, y eso es lo primero que hay que comprobar.

Ejemplos:
  scripts/prisma.py brazopiernamano
  scripts/prisma.py -t lf -g 5 t_j2 t_j3 t_j5
  scripts/prisma.py -i
"""
import argparse
import os
import select
import sys
import termios
import time

TERMINADORES = {"crlf": b"\r\n", "lf": b"\n", "cr": b"\r", "none": b""}
BAUDIOS = {1200: termios.B1200, 9600: termios.B9600, 19200: termios.B19200,
           38400: termios.B38400, 57600: termios.B57600, 115200: termios.B115200}


def abrir(puerto, baudios):
    fd = os.open(puerto, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    iflag, oflag, cflag, lflag, ispeed, ospeed, cc = attrs
    # Modo crudo, 8N1, sin control de flujo
    iflag = 0
    oflag = 0
    lflag = 0
    cflag = termios.CS8 | termios.CREAD | termios.CLOCAL
    velocidad = BAUDIOS[baudios]
    termios.tcsetattr(fd, termios.TCSANOW,
                      [iflag, oflag, cflag, lflag, velocidad, velocidad, cc])
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def escuchar(fd, segundos):
    fin = time.monotonic() + segundos
    recibido = b""
    while True:
        queda = fin - time.monotonic()
        if queda <= 0:
            break
        r, _, _ = select.select([fd], [], [], queda)
        if r:
            try:
                trozo = os.read(fd, 1024)
            except BlockingIOError:
                continue
            if trozo:
                if escuchar.desde is not None:
                    ms = int((time.monotonic() - escuchar.desde) * 1000)
                    for linea in trozo.decode("ascii", errors="replace").splitlines():
                        if linea.strip():
                            print(f"    +{ms:5d} ms  {linea}")
                recibido += trozo
    return recibido


# Instante del último envío: escuchar() lo usa para imprimir cuánto tarda cada respuesta
escuchar.desde = None


def mostrar(recibido, cuando):
    if not recibido:
        print(f"  {cuando}: (nada)")
        return
    texto = recibido.decode("ascii", errors="replace")
    print(f"  {cuando}: {len(recibido)} bytes")
    print(f"    texto: {texto!r}")
    print(f"    hex:   {recibido.hex(' ')}")


def enviar(fd, comando, terminador, escucha):
    datos = comando.encode("ascii") + terminador
    t = time.strftime("%H:%M:%S")
    print(f"[{t}] -> {datos!r}")
    os.write(fd, datos)
    termios.tcdrain(fd)
    escuchar.desde = time.monotonic()
    recibido = escuchar(fd, escucha)
    # Si el comando es válido (ACK) y aún no ha terminado, esperar al Ready antes de seguir:
    # lo que se envía mientras está ocupado se encola y desordena las respuestas.
    if enviar.hasta_ready and b"ACK" in recibido:
        limite = time.monotonic() + 20
        while b"Ready" not in recibido and time.monotonic() < limite:
            recibido += escuchar(fd, 0.5)
    mostrar(recibido, "respuesta")


enviar.hasta_ready = False


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("comandos", nargs="*")
    ap.add_argument("-p", "--puerto", default="/dev/cu.usbmodemE8C6EE243")
    ap.add_argument("-b", "--baudios", type=int, default=9600, choices=sorted(BAUDIOS))
    ap.add_argument("-t", "--terminador", default="crlf", choices=TERMINADORES)
    ap.add_argument("-w", "--espera-inicial", type=float, default=2)
    ap.add_argument("-g", "--entre", type=float, default=3)
    ap.add_argument("-l", "--escucha", type=float, default=1)
    ap.add_argument("-i", "--interactivo", action="store_true")
    ap.add_argument("-r", "--hasta-ready", action="store_true",
                    help="tras un ACK, esperar al Ready (hasta 20 s) antes del siguiente comando")
    a = ap.parse_args()

    if not a.comandos and not a.interactivo:
        ap.error("indica uno o más comandos, o -i")

    terminador = TERMINADORES[a.terminador]
    enviar.hasta_ready = a.hasta_ready
    print(f"Abriendo {a.puerto} a {a.baudios} 8N1, terminador {a.terminador}")
    fd = abrir(a.puerto, a.baudios)
    try:
        # Lo que mande la placa al arrancar (mensaje de bienvenida, basura del reinicio...)
        mostrar(escuchar(fd, a.espera_inicial), f"primeros {a.espera_inicial:g} s")
        if a.interactivo:
            print("Escribe un comando por línea (Ctrl-D para salir)")
            for linea in sys.stdin:
                linea = linea.strip()
                if linea:
                    enviar(fd, linea, terminador, a.escucha)
        else:
            for n, comando in enumerate(a.comandos):
                if n:
                    time.sleep(max(0.0, a.entre - a.escucha))
                enviar(fd, comando, terminador, a.escucha)
    finally:
        os.close(fd)
        print("Puerto cerrado")


if __name__ == "__main__":
    main()
