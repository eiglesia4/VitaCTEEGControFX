package com.vitact.eegcontrol;

import java.io.File;
import java.io.IOException;
import java.util.function.BooleanSupplier;
import javax.sound.sampled.AudioFormat;
import javax.sound.sampled.AudioInputStream;
import javax.sound.sampled.AudioSystem;
import javax.sound.sampled.Clip;
import javax.sound.sampled.LineUnavailableException;
import javax.sound.sampled.UnsupportedAudioFileException;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;

/**
 * Sonido corto precargado en un {@link Clip} de Java Sound, para que la marca de un
 * {@code SONAR} coincida con el inicio real del sonido (EEGFX-49).
 * <p>
 * Con el {@code MediaPlayer} de JavaFX cada {@code SONAR} creaba un reproductor nuevo y el
 * protocolo seguía en cuanto se pedía reproducir: la marca salía unos 60 ms antes de que
 * sonara, con variación de un tono a otro. Aquí el audio ya está decodificado en memoria y
 * {@link #playAndWaitOnset} no vuelve hasta que el dispositivo empieza a consumir muestras,
 * así que el {@code MARCAR} siguiente cae en el inicio del sonido.
 * <p>
 * El audio se convierte al cargar a PCM de 16 bits con signo: el {@code MediaPlayer} de
 * JavaFX en Windows no reproduce WAV en coma flotante (32 bits), y así suenan igual en
 * todas las plataformas.
 * <p>
 * Solo se usa para ficheros que Java Sound sabe leer (WAV, AIFF, AU) de hasta
 * {@link #MAX_MILLIS}; el resto, o si no hay línea de audio disponible, sigue con el
 * {@code MediaPlayer} de siempre.
 */
public final class SoundClip {

	/** Duración máxima para precargar: por encima, el MediaPlayer evita tenerlo en memoria. */
	public static final long MAX_MILLIS = 60_000;

	private static final Logger logger = LogManager.getLogger(SoundClip.class);

	private final Clip clip;
	private final String name;

	private SoundClip(Clip clip, String name) {
		this.clip = clip;
		this.name = name;
	}

	/**
	 * Precarga el fichero en un Clip abierto.
	 *
	 * @return el clip, o null si el fichero no es apto (formato que Java Sound no lee,
	 * demasiado largo, sin línea de audio): en ese caso hay que usar el MediaPlayer
	 */
	public static SoundClip load(File file) {
		try (AudioInputStream source = AudioSystem.getAudioInputStream(file)) {
			AudioFormat in = source.getFormat();
			long frames = source.getFrameLength();
			if (frames == AudioSystem.NOT_SPECIFIED || in.getFrameRate() <= 0) {
				logger.info(file.getName() + ": duración desconocida, se reproduce con MediaPlayer");
				return null;
			}
			long millis = Math.round(frames * 1000.0 / in.getFrameRate());
			if (millis > MAX_MILLIS) {
				logger.info(file.getName() + ": dura " + millis + " ms, más de " + MAX_MILLIS
						+ "; se reproduce con MediaPlayer");
				return null;
			}
			AudioFormat pcm16 = new AudioFormat(AudioFormat.Encoding.PCM_SIGNED,
					in.getSampleRate(), 16, in.getChannels(), in.getChannels() * 2,
					in.getSampleRate(), false);
			Clip clip = AudioSystem.getClip();
			try (AudioInputStream converted = in.matches(pcm16) ? null
					: AudioSystem.getAudioInputStream(pcm16, source)) {
				clip.open(converted != null ? converted : source);
			} catch (IOException | LineUnavailableException | RuntimeException e) {
				clip.close();
				throw e;
			}
			if (!in.matches(pcm16))
				logger.info(file.getName() + ": convertido de " + in + " a PCM 16 bits");
			return new SoundClip(clip, file.getName());
		} catch (UnsupportedAudioFileException e) {
			logger.info(file.getName() + ": formato que Java Sound no lee, se reproduce con "
					+ "MediaPlayer");
		} catch (IOException | LineUnavailableException | IllegalArgumentException e) {
			logger.warn(file.getName() + ": no se puede precargar (" + e + "), se reproduce "
					+ "con MediaPlayer");
		}
		return null;
	}

	public String getName() {
		return name;
	}

	/**
	 * Reproduce desde el principio y espera a que el dispositivo empiece a sonar.
	 *
	 * @param timeoutMillis tiempo máximo de espera al inicio; pasado, se sigue sin esperar más
	 * @param stop          condición de parada del protocolo, para no quedarse esperando
	 * @return milisegundos desde la orden hasta el inicio del sonido, o -1 si no se detectó
	 */
	public long playAndWaitOnset(long timeoutMillis, BooleanSupplier stop) {
		clip.stop();
		clip.flush();
		clip.setFramePosition(0);
		long start = System.nanoTime();
		clip.start();
		long limit = timeoutMillis * 1_000_000L;
		while (clip.getLongFramePosition() == 0) {
			if (System.nanoTime() - start > limit || stop.getAsBoolean())
				return -1;
			Thread.onSpinWait();
		}
		return (System.nanoTime() - start) / 1_000_000L;
	}

	/** True mientras está sonando. */
	public boolean isPlaying() {
		return clip.isRunning();
	}

	public void stop() {
		clip.stop();
	}

	/** Libera la línea de audio. Sin esto, tras varios protocolos no quedarían líneas. */
	public void close() {
		clip.stop();
		clip.close();
	}
}
