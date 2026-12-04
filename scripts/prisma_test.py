#!/usr/bin/env python3
"""Prueba guiada del estimulador Prisma con el firmware nuevo de Guillermo.

Envía uno a uno los 13 comandos del firmware, espera a que cada uno termine (Ready) y
pregunta al operador qué se ha activado. Al final escribe un informe con, por cada
comando, lo que se esperaba, lo que contestó la placa y lo que se observó.

Uso:
  scripts/prisma_test.py [-p PUERTO] [--auto] [--solo CMD [CMD ...]]

  -p PUERTO   puerto serie (por defecto /dev/cu.usbmodemE8C6EE243)
  --auto      no pregunta: solo registra respuestas y tiempos (sin observaciones)
  --solo      prueba solo los comandos indicados, en ese orden

Antes de la tanda se comprueba que:
  - la placa contesta Error a un comando que no existe;
  - motor1, válido en el firmware anterior (Reju v1.0), ya no lo es.

Durante la prueba, tras cada comando:
  Enter       se activó lo esperado
  texto       lo que se activó de verdad (p. ej. "puerto 3", "nada", "olor y puerto 2")
  r           repetir el comando
  q           terminar (se escribe el informe con lo probado)

Usa las funciones de scripts/prisma.py (solo biblioteca estándar).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prisma  # noqa: E402

# Del firmware que envió Guillermo (comentario de la tabla INTERACCIONES):
# comando -> (salidas, olor)
COMANDOS = [
    # Pruebas: una salida cada vez. Primero, para identificar cada conector.
    ("t_j2", "solo BRAZO (J2)"),
    ("t_j3", "solo PIERNA (J3)"),
    ("t_j5", "solo MANO (J5)"),
    ("t_j7", "solo CUELLO (J7)"),
    ("t_j8", "solo OLOR (J8), sin vibración"),
    ("t_j9", "solo D9 directo (DIAFRAGMA, J9)"),
    # Combinados: los que usan los protocolos.
    ("brazopiernamano", "BRAZO + PIERNA + MANO + CUELLO"),
    ("brazomano", "BRAZO + MANO"),
    ("pierna", "PIERNA"),
    ("mano", "MANO"),
    ("cuello", "CUELLO"),
    ("diafragmacuello", "DIAFRAGMA + CUELLO"),
    ("olordiafragma", "DIAFRAGMA + OLOR"),
]

TIMEOUT_READY = 20.0


def enviar_y_esperar(fd, comando):
    """Envía el comando y escucha hasta Ready o Error. Devuelve (resultado, ms_ack, ms_fin, texto)."""
    os.write(fd, comando.encode("ascii") + b"\r\n")
    prisma.termios.tcdrain(fd)
    inicio = time.monotonic()
    prisma.escuchar.desde = inicio
    recibido = b""
    ms_ack = ms_fin = None
    limite = inicio + TIMEOUT_READY
    while time.monotonic() < limite:
        trozo = prisma.escuchar(fd, 0.05)
        if not trozo:
            # Sin ACK ni Error en el primer segundo: la placa no responde
            if not recibido and time.monotonic() - inicio > 1.0:
                break
            continue
        recibido += trozo
        ms = int((time.monotonic() - inicio) * 1000)
        if ms_ack is None and b"ACK" in recibido:
            ms_ack = ms
        if b"Ready" in recibido or b"Error" in recibido:
            ms_fin = ms
            break
    texto = recibido.decode("ascii", errors="replace").strip().replace("\r\n", " | ")
    if b"Error" in recibido:
        resultado = "ERROR"
    elif b"Ready" in recibido:
        resultado = "OK"
    elif b"ACK" in recibido:
        resultado = "SIN READY"
    else:
        resultado = "SIN RESPUESTA"
    return resultado, ms_ack, ms_fin, texto


def preguntar(esperado):
    try:
        r = input(f"    ¿Qué se ha activado? [Enter = {esperado} | texto | r | q]: ").strip()
    except EOFError:
        return "q"
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-p", "--puerto", default="/dev/cu.usbmodemE8C6EE243")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--solo", nargs="+", metavar="CMD")
    a = ap.parse_args()

    comandos = COMANDOS
    if a.solo:
        conocidos = dict(COMANDOS)
        desconocidos = [c for c in a.solo if c not in conocidos]
        if desconocidos:
            ap.error("comandos que no están en el firmware: " + ", ".join(desconocidos))
        comandos = [(c, conocidos[c]) for c in a.solo]

    print(f"Abriendo {a.puerto} a 9600 8N1, terminador \\r\\n")
    fd = prisma.abrir(a.puerto, 9600)
    filas = []
    try:
        prisma.mostrar(prisma.escuchar(fd, 2), "primeros 2 s")

        print("\nComprobaciones previas")
        for comando, esperado in (("comando_inexistente", "ERROR"), ("motor1", "ERROR")):
            resultado, _, _, texto = enviar_y_esperar(fd, comando)
            marca = "ok" if resultado == esperado else "INESPERADO"
            print(f"  {comando:20s} -> {resultado:13s} ({texto})  [{marca}]")
            filas.append((comando, f"debe dar {esperado}", resultado, None, None, texto, marca))

        print(f"\nTanda de {len(comandos)} comandos")
        i = 0
        while i < len(comandos):
            comando, esperado = comandos[i]
            print(f"\n[{time.strftime('%H:%M:%S')}] {comando}  (esperado: {esperado})")
            resultado, ms_ack, ms_fin, texto = enviar_y_esperar(fd, comando)
            print(f"  -> {resultado}  ACK {ms_ack} ms, fin {ms_fin} ms")
            if a.auto:
                observado = ""
                time.sleep(1)
            else:
                observado = preguntar(esperado)
                if observado.lower() == "r":
                    continue
                if observado.lower() == "q":
                    break
                if observado == "":
                    observado = "lo esperado"
            filas.append((comando, esperado, resultado, ms_ack, ms_fin, texto, observado))
            i += 1
    except KeyboardInterrupt:
        print("\nInterrumpido")
    finally:
        os.close(fd)

    escribir_informe(filas, a.puerto)


def escribir_informe(filas, puerto):
    nombre = time.strftime("prisma_test_%Y%m%d_%H%M.txt")
    with open(nombre, "w", encoding="utf-8") as f:
        f.write(f"Prueba del Prisma  {time.strftime('%d/%m/%Y %H:%M')}  puerto {puerto}, 9600 8N1, \\r\\n\n\n")
        for comando, esperado, resultado, ms_ack, ms_fin, texto, observado in filas:
            f.write(f"{comando}\n")
            f.write(f"  esperado:   {esperado}\n")
            f.write(f"  respuesta:  {resultado}  (ACK {ms_ack} ms, fin {ms_fin} ms)  {texto}\n")
            f.write(f"  observado:  {observado}\n\n")
    print(f"\nInforme: {os.path.abspath(nombre)}")


if __name__ == "__main__":
    main()
