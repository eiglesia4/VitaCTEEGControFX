package com.vitact.eegcontrol;

import com.github.kwhat.jnativehook.GlobalScreen;
import com.github.kwhat.jnativehook.NativeHookException;
import com.github.kwhat.jnativehook.keyboard.NativeKeyEvent;
import com.github.kwhat.jnativehook.keyboard.NativeKeyListener;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.logging.Level;
import javafx.scene.input.KeyCode;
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
 * Los botones solo marcan mientras corre un protocolo: {@link #install} al arrancarlo y
 * {@link #uninstall} al terminar o pararlo. El hook del sistema se registra una sola vez, con
 * el primer protocolo, y se quita al cerrar la aplicación ({@link #shutdown}): quitarlo al
 * final de cada protocolo hacía que JNativeHook volcara una RejectedExecutionException si
 * llegaba una tecla en ese momento, y registrarlo costaba ~500 ms cada vez (EEGFX-50).
 * <p>
 * La ventana del protocolo (con foco) y el hook ven la misma pulsación. Mientras el hook no
 * haya entregado ninguna tecla, manda la ventana: en macOS el registro funciona pero, sin el
 * permiso de Monitorización de entrada, el sistema no le pasa las teclas, y con EEGFX-44 esas
 * pulsaciones se perdían. Si la misma tecla llega por los dos caminos con menos de
 * {@value #SAME_PRESS_MILLIS} ms de diferencia, cuenta una sola vez.
 * <p>
 * Mantener pulsado un botón no repite la marca: la autorepetición del teclado manda
 * pulsaciones seguidas, y solo cuenta la primera hasta que se suelta.
 * <p>
 * Un botón averiado se anula con {@code ignoredButtons} en {@code default/properties.ini}
 * (EEGFX-45): sus teclas no mandan marca ni por el hook ni por la escena.
 */
public final class GlobalButtons {

	public static final int RED_MARK = 8;
	public static final int GREEN_MARK = 9;

	private static final Logger logger = LogManager.getLogger(GlobalButtons.class);

	/** Teclas de botón válidas, tal y como se escriben en {@code ignoredButtons}. */
	private static final Set<String> BUTTON_KEYS = Set.of("1", "Z", "2", "M");

	/** Botones anulados por configuración; se fija al arrancar y luego solo se lee. */
	private static volatile Set<String> ignored = Collections.emptySet();

	/** Protocolo al que van las marcas; null cuando el hook no está activo. */
	private static volatile ProtocolThread target;
	private static NativeKeyListener listener;

	private GlobalButtons() {
	}

	/**
	 * Fija los botones que se ignoran a partir del valor de {@code ignoredButtons}: teclas
	 * separadas por comas, sin distinguir mayúsculas; vacío o null, ninguno.
	 */
	public static void configureIgnored(String value) {
		Set<String> result = new TreeSet<>();
		if (value != null) {
			for (String token : value.split(",")) {
				String key = token.trim().toUpperCase(Locale.ROOT);
				if (key.isEmpty())
					continue;
				if (BUTTON_KEYS.contains(key))
					result.add(key);
				else
					logger.warn("ignoredButtons: '" + token.trim() + "' no es un botón de "
							+ "respuesta (valores válidos: 1, 2, Z, M); se descarta");
			}
		}
		ignored = Collections.unmodifiableSet(result);
		if (!result.isEmpty())
			logger.warn("Botones de respuesta ignorados por configuración: "
					+ String.join(", ", result) + " (no mandan marca al EEG)");
	}

	/** Nombre del botón de una tecla de JavaFX, o null si no es un botón de respuesta. */
	public static String buttonName(KeyCode code) {
		switch (code) {
			case DIGIT1: return "1";
			case Z: return "Z";
			case DIGIT2: return "2";
			case M: return "M";
			default: return null;
		}
	}

	/** Nombre del botón de una tecla del hook, o null si no es un botón de respuesta. */
	static String buttonName(int nativeKeyCode) {
		switch (nativeKeyCode) {
			case NativeKeyEvent.VC_1: return "1";
			case NativeKeyEvent.VC_Z: return "Z";
			case NativeKeyEvent.VC_2: return "2";
			case NativeKeyEvent.VC_M: return "M";
			default: return null;
		}
	}

	/** True si el botón está anulado por {@code ignoredButtons}. */
	public static boolean isIgnored(String button) {
		return button != null && ignored.contains(button);
	}

	/** Marca del botón, o 0 si no es un botón de respuesta o está ignorado. */
	public static int markFor(String button) {
		if (button == null || isIgnored(button))
			return 0;
		return button.equals("1") || button.equals("Z") ? RED_MARK : GREEN_MARK;
	}

	/** Margen para tratar como una sola pulsación la misma tecla llegada por los dos caminos. */
	static final long SAME_PRESS_MILLIS = 150;

	/** True en cuanto el hook entrega alguna tecla: desde entonces los botones son cosa suya. */
	private static volatile boolean hookDelivers = false;
	/** Ya se intentó registrar el hook (con éxito o no): no se reintenta en cada protocolo. */
	private static boolean registerTried = false;
	private static final Map<String, Long> lastHookPress = new HashMap<>();
	private static final Map<String, Long> lastWindowPress = new HashMap<>();
	/** Teclas de botón pulsadas en la ventana, para ignorar la autorepetición. Hilo de JavaFX. */
	private static final Set<String> windowDown = new HashSet<>();

	/**
	 * Dirige las marcas de los botones al protocolo indicado. La primera vez registra el hook
	 * del sistema; si no se puede, los botones siguen funcionando con la ventana con foco.
	 */
	public static synchronized void install(ProtocolThread protocol) {
		target = protocol;
		if (!registerTried) {
			registerTried = true;
			register();
		}
	}

	private static void register() {
		// JNativeHook escribe en java.util.logging cada evento a nivel INFO
		java.util.logging.Logger jnh = java.util.logging.Logger.getLogger(
				GlobalScreen.class.getPackage().getName());
		jnh.setLevel(Level.WARNING);
		jnh.setUseParentHandlers(false);
		// Despacho propio: una tecla que llegue mientras se quita el hook se descarta en
		// silencio en vez de volcar una RejectedExecutionException al log
		GlobalScreen.setEventDispatcher(new ThreadPoolExecutor(1, 1, 0L, TimeUnit.MILLISECONDS,
				new LinkedBlockingQueue<>(), r -> {
					Thread t = new Thread(r, "botones-respuesta");
					t.setDaemon(true);
					return t;
				}, new ThreadPoolExecutor.DiscardPolicy()));
		try {
			GlobalScreen.registerNativeHook();
		} catch (NativeHookException | UnsatisfiedLinkError e) {
			logger.warn("No se ha podido registrar el hook de teclado del sistema ("
					+ e.getMessage() + "): los botones de respuesta solo se registran "
					+ "si la ventana del protocolo tiene el foco");
			return;
		}
		listener = new ButtonListener();
		GlobalScreen.addNativeKeyListener(listener);
		logger.info("Hook de teclado del sistema registrado para los botones de respuesta "
				+ "(marcas " + RED_MARK + " y " + GREEN_MARK + ")");
	}

	/**
	 * Deja de marcar los botones si siguen dirigidos a ese protocolo: el fin de un protocolo
	 * viejo no debe dejar sin botones a uno cargado después.
	 */
	public static synchronized void uninstall(Thread protocol) {
		if (target == protocol)
			target = null;
	}

	/** Deja de marcar los botones. El hook sigue registrado hasta {@link #shutdown}. */
	public static synchronized void uninstall() {
		target = null;
	}

	/** Quita el hook del sistema. Se llama al cerrar la aplicación. */
	public static synchronized void shutdown() {
		target = null;
		if (listener == null)
			return;
		GlobalScreen.removeNativeKeyListener(listener);
		listener = null;
		try {
			GlobalScreen.unregisterNativeHook();
		} catch (NativeHookException e) {
			logger.warn("Error al quitar el hook de teclado del sistema: " + e.getMessage());
		}
		logger.info("Hook de teclado del sistema retirado");
	}

	/** Pulsación de un botón vista por la ventana del protocolo. Hilo de JavaFX. */
	public static void windowPressed(String button) {
		if (button == null || !windowDown.add(button))
			return;
		press(button, false);
	}

	/**
	 * La ventana ha perdido el foco: las teclas que se suelten fuera no llegarán como suelta,
	 * y si se quedaran como pulsadas se ignoraría su siguiente pulsación. Hilo de JavaFX.
	 */
	public static void windowFocusLost() {
		windowDown.clear();
	}

	/** Suelta de un botón en la ventana del protocolo. Hilo de JavaFX. */
	public static void windowReleased(String button) {
		if (button != null)
			windowDown.remove(button);
	}

	/**
	 * Marca una pulsación salvo que sea la misma que ya marcó el otro camino. Sincronizado:
	 * la ventana (hilo de JavaFX) y el hook (su hilo de despacho) llegan a la vez.
	 */
	private static synchronized void press(String button, boolean fromHook) {
		ProtocolThread protocol = target;
		int mark = markFor(button);
		if (protocol == null || mark == 0)
			return;
		long now = System.currentTimeMillis();
		if (fromHook) {
			lastHookPress.put(button, now);
			Long window = lastWindowPress.get(button);
			if (window != null && now - window < SAME_PRESS_MILLIS)
				return;
		} else {
			if (hookDelivers)
				return;
			lastWindowPress.put(button, now);
			Long hook = lastHookPress.get(button);
			if (hook != null && now - hook < SAME_PRESS_MILLIS)
				return;
		}
		protocol.sendMark(mark);
	}

	/** Se ejecuta en el hilo de despacho del hook, no en el de JavaFX. */
	private static final class ButtonListener implements NativeKeyListener {
		private final Set<Integer> pressed = new HashSet<>();

		@Override
		public void nativeKeyPressed(NativeKeyEvent e) {
			if (!hookDelivers) {
				hookDelivers = true;
				logger.info("El hook de teclado del sistema recibe teclas: los botones se "
						+ "marcan aunque la ventana no tenga el foco");
			}
			String button = buttonName(e.getKeyCode());
			if (button == null || !pressed.add(e.getKeyCode()))
				return;
			press(button, true);
		}

		@Override
		public void nativeKeyReleased(NativeKeyEvent e) {
			pressed.remove(e.getKeyCode());
		}
	}
}
