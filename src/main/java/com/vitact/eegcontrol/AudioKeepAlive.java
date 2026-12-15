package com.vitact.eegcontrol;

import javax.sound.sampled.AudioFormat;
import javax.sound.sampled.AudioSystem;
import javax.sound.sampled.LineUnavailableException;
import javax.sound.sampled.SourceDataLine;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;

/**
 * Mantiene la salida de audio despierta emitiendo silencio mientras corre un protocolo con
 * sonidos precargados (EEGFX-49).
 * <p>
 * Si la salida está parada, cada {@link SoundClip} tiene que arrancarla: con altavoces o
 * auriculares con cable eso añade unos 30 ms; con auriculares Bluetooth el enlace se
 * duerme en el silencio y al despertar se pierden los primeros 200-300 ms, así que un tono
 * de 100 ms no llega a oírse (comprobado el 15/12/2026 con TONO1000/TONO500). Con la salida
 * ya en marcha, el sonido arranca 1-12 ms después de la orden en cualquier dispositivo.
 * <p>
 * Ojo: con Bluetooth sigue habiendo un retardo de codificación de 150-250 ms que no se ve
 * desde Java, así que la marca saldrá antes que el sonido. Para EEG, auriculares con cable.
 */
public final class AudioKeepAlive {

	private static final Logger logger = LogManager.getLogger(AudioKeepAlive.class);
	/** 44,1 kHz, 16 bits, estéreo: el formato más común de las salidas. */
	private static final AudioFormat FORMAT = new AudioFormat(44100, 16, 2, true, false);
	/** 50 ms de búfer: suficiente para no vaciarse y poco para que se note al cerrar. */
	private static final int BUFFER_BYTES = 8820;

	private static SourceDataLine line;
	private static Thread writer;
	private static Thread owner;
	private static volatile boolean running;

	private AudioKeepAlive() {
	}

	/** Abre la salida de silencio para el protocolo indicado. Si ya estaba abierta, la reasigna. */
	public static synchronized void start(Thread protocol) {
		owner = protocol;
		if (writer != null)
			return;
		try {
			SourceDataLine l = AudioSystem.getSourceDataLine(FORMAT);
			l.open(FORMAT, BUFFER_BYTES);
			l.start();
			line = l;
		} catch (LineUnavailableException | IllegalArgumentException | SecurityException e) {
			logger.warn("No se puede mantener despierta la salida de audio (" + e + "); cada "
					+ "sonido tendrá que arrancarla y con auriculares Bluetooth los sonidos "
					+ "cortos pueden no oírse");
			return;
		}
		running = true;
		SourceDataLine l = line;
		writer = new Thread(() -> {
			byte[] silence = new byte[BUFFER_BYTES / 5];
			while (running)
				l.write(silence, 0, silence.length);
		}, "audio-keepalive");
		writer.setDaemon(true);
		writer.start();
		logger.info("Salida de audio mantenida en marcha durante el protocolo");
	}

	/** Cierra la salida solo si sigue asignada a ese protocolo (el fin de uno viejo no la quita). */
	public static synchronized void stop(Thread protocol) {
		if (owner == protocol)
			stop();
	}

	/** Cierra la salida de silencio. No hace nada si no estaba abierta. */
	public static synchronized void stop() {
		owner = null;
		if (writer == null)
			return;
		running = false;
		// stop() y close() desbloquean el write() en curso
		line.stop();
		line.flush();
		line.close();
		try {
			writer.join(500);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
		}
		writer = null;
		line = null;
		logger.info("Salida de audio liberada");
	}
}
