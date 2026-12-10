package com.vitact.eegcontrol;

import com.github.kwhat.jnativehook.GlobalScreen;
import com.github.kwhat.jnativehook.NativeHookException;
import com.github.kwhat.jnativehook.keyboard.NativeKeyEvent;
import com.github.kwhat.jnativehook.keyboard.NativeKeyListener;
import java.util.HashSet;
import java.util.Set;
import java.util.logging.Level;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;

/**
 * Captura los botones de respuesta del sujeto con un hook de teclado del sistema, de modo
 * que la marca llega al EEG aunque la ventana del protocolo no tenga el foco (EEGFX-44).
 * <p>
 * Botón rojo = teclas {@code 1} o {@code Z} → marca {@value #RED_MARK}; botón verde = teclas
 * {@code 2} o {@code M} → marca {@value #GREEN_MARK}. Son las mismas teclas y marcas que
 * gestionaba la escena del protocolo.
 * <p>
 * El hook solo está activo mientras corre un protocolo: {@link #install} al arrancarlo y
 * {@link #uninstall} al terminar o pararlo, para no capturar el teclado fuera de la prueba.
 * Si no se puede registrar (en macOS hace falta el permiso de Accesibilidad), se queda
 * inactivo y la escena sigue atendiendo los botones como antes, con el foco.
 * <p>
 * Mantener pulsado un botón no repite la marca: la autorepetición del teclado manda
 * pulsaciones seguidas, y solo cuenta la primera hasta que se suelta.
 */
public final class GlobalButtons {

	public static final int RED_MARK = 8;
	public static final int GREEN_MARK = 9;

	private static final Logger logger = LogManager.getLogger(GlobalButtons.class);

	/** Protocolo al que van las marcas; null cuando el hook no está activo. */
	private static volatile ProtocolThread target;
	private static NativeKeyListener listener;

	private GlobalButtons() {
	}

	/** Marca de la tecla, o 0 si no es un botón de respuesta. */
	static int markFor(int nativeKeyCode) {
		switch (nativeKeyCode) {
			case NativeKeyEvent.VC_1:
			case NativeKeyEvent.VC_Z:
				return RED_MARK;
			case NativeKeyEvent.VC_2:
			case NativeKeyEvent.VC_M:
				return GREEN_MARK;
			default:
				return 0;
		}
	}

	/** True si el hook está capturando los botones: la escena no debe marcarlos otra vez. */
	public static boolean isActive() {
		return target != null;
	}

	/**
	 * Registra el hook y dirige las marcas al protocolo indicado. Si ya estaba activo, solo
	 * cambia el protocolo destino.
	 *
	 * @return true si el hook queda activo
	 */
	public static synchronized boolean install(ProtocolThread protocol) {
		if (listener != null) {
			target = protocol;
			return true;
		}
		// JNativeHook escribe en java.util.logging cada evento a nivel INFO
		java.util.logging.Logger jnh = java.util.logging.Logger.getLogger(
				GlobalScreen.class.getPackage().getName());
		jnh.setLevel(Level.WARNING);
		jnh.setUseParentHandlers(false);
		try {
			GlobalScreen.registerNativeHook();
		} catch (NativeHookException | UnsatisfiedLinkError e) {
			logger.warn("No se ha podido registrar el hook de teclado del sistema ("
					+ e.getMessage() + "): los botones de respuesta solo se registran "
					+ "si la ventana del protocolo tiene el foco");
			return false;
		}
		listener = new ButtonListener();
		target = protocol;
		GlobalScreen.addNativeKeyListener(listener);
		logger.info("Botones de respuesta capturados a nivel de sistema (marcas "
				+ RED_MARK + " y " + GREEN_MARK + ")");
		return true;
	}

	/**
	 * Quita el hook solo si sigue dirigido a ese protocolo: el fin de un protocolo viejo no
	 * debe dejar sin botones a uno cargado después.
	 */
	public static synchronized void uninstall(Thread protocol) {
		if (target == protocol)
			uninstall();
	}

	/** Quita el hook. No hace nada si no estaba activo. */
	public static synchronized void uninstall() {
		if (listener == null)
			return;
		target = null;
		GlobalScreen.removeNativeKeyListener(listener);
		listener = null;
		try {
			GlobalScreen.unregisterNativeHook();
		} catch (NativeHookException e) {
			logger.warn("Error al quitar el hook de teclado del sistema: " + e.getMessage());
		}
		logger.info("Hook de teclado del sistema retirado");
	}

	/** Se ejecuta en el hilo de despacho de JNativeHook, no en el de JavaFX. */
	private static final class ButtonListener implements NativeKeyListener {
		private final Set<Integer> pressed = new HashSet<>();

		@Override
		public void nativeKeyPressed(NativeKeyEvent e) {
			int mark = markFor(e.getKeyCode());
			if (mark == 0 || !pressed.add(e.getKeyCode()))
				return;
			ProtocolThread protocol = target;
			if (protocol != null)
				protocol.sendMark(mark);
		}

		@Override
		public void nativeKeyReleased(NativeKeyEvent e) {
			pressed.remove(e.getKeyCode());
		}
	}
}
