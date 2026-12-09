#!/usr/bin/env python3
"""Genera un protocolo ELA sincronizado a partir de una "Lista Marcas Sincronizadas" (Word).

Uso:
  scripts/sincronizados.py LISTA.docx PROTOCOLO.txt WORD_SALIDA.docx ETIQUETA

  LISTA.docx        lista de Juanan: una tabla con las columnas Estímulo multisensorial,
                    Acción, minuto:segundo:fotograma (24 fps), milisegundos desde el inicio
                    e intervalo
  PROTOCOLO.txt     protocolo que se genera (normalmente en default/protoc/)
  WORD_SALIDA.docx  copia de la lista con una columna más, "Vibración en el protocolo sin
                    solapes" (SÍ/NO). El Word original no se modifica
  ETIQUETA          texto para el título del protocolo, p. ej. "actualizada 2026-12-05"

El protocolo lanza el vídeo y, en el milisegundo de cada fila (contado desde que arranca el
vídeo), envía la vibración al Prisma (VIBRAR g_<comando>) y una marca al EEG: MARCA 1 para el
cuello y MARCA 2 para el resto. Las esperas se calculan entre instantes ya redondeados, así
que el error no se acumula (máx. 0,5 ms).

El Prisma tarda ~1 s en atender cada comando y encola lo que le llega mientras tanto
(comprobado el 04/12/2026), lo que retrasaría las vibraciones respecto a las marcas. Por eso
se elimina todo estímulo que llega antes de que el Prisma termine con el último enviado; en
el protocolo queda como comentario "ELIMINADO" y en el Word como "NO".

El nombre del vídeo del LANZAR es provisional (ELA_SINCRONIZADOS.mp4): cambiarlo por el real.
Solo usa la biblioteca estándar de Python (EEGFX-43).
"""
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

if len(sys.argv) != 5:
    sys.exit(__doc__)
src, out_prot, out_docx, etiqueta = sys.argv[1:5]
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

# --- Lectura de la tabla -------------------------------------------------------------------
root = ET.fromstring(zipfile.ZipFile(src).read('word/document.xml'))
trs = root.find(W + 'body').find('.//' + W + 'tbl').findall(W + 'tr')
rows = [[''.join(t.text or '' for t in tc.iter(W + 't')).strip() for tc in tr.findall(W + 'tc')]
        for tr in trs][1:]

CMD = {'Músculos cuello': 'g_cuello',
       'Músculos brazos piernas y diafragma': 'g_brazopiernamano',
       'Músculos piernas y brazos': 'g_brazopiernamano',
       'Dedos': 'g_mano',
       'Músculos brazos y dedos': 'g_brazomano',
       'Olor y diafragma': 'g_olordiafragma'}
# Tiempo que el Prisma está ocupado por comando (envío -> Ready), medido el 04/12/2026.
# Lo que recibe mientras está ocupado lo encola (comprobado con parejas el 04/12/2026).
BUSY = {'g_brazopiernamano': 990, 'g_olordiafragma': 1030}
DEF_BUSY = 980

if not rows or any(len(r) != 5 for r in rows):
    sys.exit('La tabla no tiene el formato esperado (5 columnas)')
instantes = [float(r[3].replace(',', '.')) for r in rows]
if any(b <= a for a, b in zip(instantes, instantes[1:])):
    sys.exit('Los milisegundos de la lista no son crecientes')

desconocidos = sorted({r[0] for r in rows} - set(CMD))
if desconocidos:
    sys.exit('Estímulos sin comando del Prisma: ' + ', '.join(desconocidos))

# --- Decisión: se conserva o se elimina cada estímulo -----------------------------------------
estado = []          # (conservado, texto para el Word)
free_at = 0
last = None
for i, r in enumerate(rows, 1):
    ms = float(r[3].replace(',', '.'))
    cmd = CMD[r[0]]
    mark = 1 if r[0] == 'Músculos cuello' else 2
    if ms < free_at:
        estado.append((False, f'NO: se pisa con la de {rows[last - 1][2]}', last, round(free_at)))
    else:
        estado.append((True, f'SÍ: {cmd} (MARCA {mark})', None, None))
        free_at = ms + BUSY.get(cmd, DEF_BUSY)
        last = i
kept = sum(1 for e in estado if e[0])
dropped = len(estado) - kept

# --- Protocolo ---------------------------------------------------------------------------------
out = []
w = out.append
prev_t = 0
scene = None
for i, (r, e) in enumerate(zip(rows, estado), 1):
    est, sc, tc = r[0], r[1], r[2]
    t = round(float(r[3].replace(',', '.')))
    cmd = CMD[est]
    mark = 1 if est == 'Músculos cuello' else 2
    if sc != scene:
        w('')
        w(f'; ---- {sc} - {est} ({cmd}, MARCA {mark}) ----')
        scene = sc
    if not e[0]:
        w(f'; {i:03d}  {sc}  {tc}  t={t} ms  ELIMINADO: se pisa con el {e[2]:03d} '
          f'(el Prisma está ocupado hasta t={e[3]} ms)')
        continue
    w(f'; {i:03d}  {sc}  {tc}  t={t} ms')
    w(f'ESPERAR {t - prev_t}')
    w(f'VIBRAR {cmd}')
    w(f'MARCAR {mark}')
    prev_t = t

head = f'''ELA sincronizados sin solapes - vibración Prisma y marcas EEG sobre vídeo (lista Juanan {etiqueta})
;==============================================================================
; PROTOCOLO ELA SINCRONIZADOS SIN SOLAPES - VIBRACIÓN PRISMA + REGISTRO EEG
;
; Generado a partir de {src.rsplit('/', 1)[-1]}
; ({len(rows)} estímulos, vídeo a 24 fps, t=0 es el inicio de la secuencia).
; Se conservan {kept} estímulos y se eliminan {dropped}.
;
; ELIMINACIÓN DE SOLAPES
;   El Prisma tarda en atender cada comando (del envío al Ready, medido el
;   04/12/2026): 980 ms en general, 990 ms g_brazopiernamano y 1030 ms
;   g_olordiafragma. Lo que recibe mientras está ocupado lo pone en cola y lo
;   ejecuta tarde. Para que cada vibración caiga en su instante, se elimina
;   todo estímulo que llega antes de que el Prisma acabe con el último enviado.
;   Un estímulo eliminado no lleva VIBRAR ni MARCAR: queda solo como
;   comentario "ELIMINADO", indicando con qué estímulo se pisa.
;   OJO: las ráfagas cada 1000 ms (VIENTO, FIESTA) dejan solo 10-20 ms de
;   margen; si el Prisma fuera algo más lento, se pisarían.
;
; MARCAS AL EEG
;   MARCA 1 => vibración de CUELLO
;   MARCA 2 => resto de vibraciones (brazos, piernas, dedos, diafragma, olor)
;
; TEMPORIZACIÓN
;   Cada VIBRAR + MARCAR se lanza en el milisegundo de la lista, contado desde
;   el arranque real del vídeo (LANZAR). ESPERAR solo admite enteros: cada
;   instante se redondea al milisegundo y la espera es la diferencia entre
;   instantes ya redondeados, así que el error no se acumula (máx. 0,5 ms).
;
; ESTÍMULO DE LA LISTA                     COMANDO PRISMA
;   Músculos cuello                        g_cuello
;   Músculos brazos piernas y diafragma    g_brazopiernamano  (*)
;   Músculos piernas y brazos              g_brazopiernamano  (*)
;   Músculos brazos y dedos                g_brazomano
;   Dedos                                  g_mano
;   Olor y diafragma                       g_olordiafragma
;   (*) No hay comando exacto: g_brazopiernamano activa también mano y CUELLO.
;
; VÍDEO: cambiar el nombre del LANZAR por el del fichero real, que debe estar
; en default/Multimedia/.
;==============================================================================

FULLSCREEN true
USE_EEG true
USE_PRISMA true
USE_MATRIX false
USE_GLOVE false
KGS_VIBRATE false
CENTER_MOUSE true
USE_SPACEKEY false

INICIAR inicio-experimento.png
ESPERAR 3000

LANZAR "ELA_SINCRONIZADOS.mp4"'''
tail = '''
; Deja terminar el vídeo antes de cerrar el protocolo
ESPERAR_VIDEO

TERMINAR
'''
open(out_prot, 'w', encoding='utf-8').write(head + '\n'.join(out) + '\n' + tail)

# --- Word con la columna nueva ------------------------------------------------------------------
zin = zipfile.ZipFile(src)
x = zin.read('word/document.xml').decode('utf-8')
grid = re.search(r'<w:tblGrid>(.*?)</w:tblGrid>', x, re.S)
old = [int(g) for g in re.findall(r'<w:gridCol w:w="(\d+)"/>', grid.group(1))]
assert len(old) == 5, old
total = sum(old)
NEW_COL = 2138
widths = [1650, 1400, 1300, 1500, 1650]
widths = [round(v * (total - NEW_COL) / sum(widths)) for v in widths]
widths[-1] += (total - NEW_COL) - sum(widths)
widths.append(NEW_COL)
x = x[:grid.start(1)] + ''.join(f'<w:gridCol w:w="{v}"/>' for v in widths) + x[grid.end(1):]
for o, n in zip(old, widths):
    x = x.replace(f'<w:tcW w:w="{o}" w:type="dxa"/>', f'<w:tcW w:w="{n}" w:type="dxa"/>')


def nueva_celda(tc, texto, fill=None, bold=False):
    tcPr = re.search(r'<w:tcPr>.*?</w:tcPr>', tc, re.S).group(0)
    tcPr = re.sub(r'<w:tcW w:w="\d+" w:type="dxa"/>', f'<w:tcW w:w="{NEW_COL}" w:type="dxa"/>', tcPr)
    if fill:
        tcPr = re.sub(r'<w:shd [^>]*/>', '', tcPr)
        tcPr = tcPr.replace(f'<w:tcW w:w="{NEW_COL}" w:type="dxa"/>',
                            f'<w:tcW w:w="{NEW_COL}" w:type="dxa"/>'
                            f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>', 1)
    pPr = re.search(r'<w:pPr>.*?</w:pPr>', tc, re.S).group(0)
    rpr = '<w:rPr>' + ('<w:b/>' if bold else '') + '<w:lang w:val="es-ES"/></w:rPr>'
    return (f'<w:tc>{tcPr}<w:p>{pPr}<w:r>{rpr}'
            f'<w:t xml:space="preserve">{escape(texto)}</w:t></w:r></w:p></w:tc>')


trs = list(re.finditer(r'<w:tr[ >].*?</w:tr>', x, re.S))
assert len(trs) == len(rows) + 1, (len(trs), len(rows))
partes = []
pos = 0
for n, m in enumerate(trs):
    tr = m.group(0)
    last_tc = re.findall(r'<w:tc>.*?</w:tc>', tr, re.S)[-1]
    if n == 0:
        celda = nueva_celda(last_tc, 'Vibración en el protocolo sin solapes', bold=True)
    else:
        ok, txt = estado[n - 1][:2]
        celda = nueva_celda(last_tc, txt, fill=None if ok else 'FBE3E3')
    partes.append(x[pos:m.start()])
    partes.append(tr.replace('</w:tr>', celda + '</w:tr>'))
    pos = m.end()
partes.append(x[pos:])
x = ''.join(partes)

with zipfile.ZipFile(out_docx, 'w', zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        if item.filename.endswith('/'):
            continue
        data = x.encode('utf-8') if item.filename == 'word/document.xml' else zin.read(item.filename)
        zout.writestr(item, data)

print(f'{len(rows)} estímulos: {kept} conservados, {dropped} eliminados')
