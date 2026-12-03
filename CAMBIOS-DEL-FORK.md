# Cambios de Terpi-Fork-J4three6

## v1.2.0-j4three6.5

### Motor de subtítulos

- **F12**, con la asignación predeterminada, o **Ajustes → Motor y atajos** alterna entre Vosk y los subtítulos de Windows y Chrome. La elección se guarda. Si Terpi arranca en modo subtítulos, carga los modelos Vosk solo cuando se cambia a ese motor.
- El motor de subtítulos lee **Windows para inglés** y **Chrome para español al mismo tiempo**. Reconoce los títulos localizados **«Subtítulos en directo»** y **«Subtítulos automáticos»**. La barra de título y el estado de Terpi identifican las fuentes.
- Cada fuente mantiene su propio párrafo. Terpi incorpora correcciones y desplazamientos del subtítulo mientras está abierto, conserva la hora en que detectó el inicio y cierra el párrafo después del intervalo configurado sin cambios de texto. Argos traduce al cerrar el párrafo.
- En modo subtítulos, cada ventana aporta su propio idioma. Auto ID, Espacio y el atajo de cambio de idioma se reservan para Vosk.

### Atajos y ventana

- **Ajustes → Motor y atajos** permite reasignar **F1–F12** o dejar teclas libres. Al asignar una acción que ya tiene tecla, se intercambian las asignaciones. Por defecto, **F1** abre Vista única, **F2** Vista dividida, **F3** Vistas separadas y **F4** limpia la conversación.
- **Ocultar** activa directamente **Sin bordes**. Al salir de ese modo reaparecen todos los controles. Se eliminó el estado intermedio de ventana con marco y controles plegados.
- **Ajustes → Apariencia → Siempre encima en Sin bordes** guarda la preferencia y la aplica solo en ese modo.
- **Shift + la tecla asignada a Cerrar Terpi** reinicia la aplicación después de guardar la configuración de la ventana. Con la asignación predeterminada es **Shift + F10**. La tecla sola sigue cerrando Terpi.

## v1.2.0-j4three6.4

### Ventana y lectura

- **F10** cierra Terpi por la misma vía que el cierre normal. Se guardan la ubicación, el tamaño y el modo de la ventana.
- **Ajustes → Tipografía** ofrece tres deslizadores de **0 a 48 px adicionales**. **Original → traducción** separa el texto y su traducción cuando comparten cuadro. **Cambio de idioma** separa bloques consecutivos de distinto idioma en **Vista única**. **Mismo idioma (2/4 vistas)** separa párrafos en **Vista dividida** y **Vistas separadas**, incluidos los cuadros de traducción. El interlineado de los renglones conserva su propio ajuste.
- **Ajustes → Apariencia → Tonos por idioma** permite elegir entre **2 y 8 tonos** para **Colores por bloque**. El valor inicial sigue siendo **3**. Cambiarlo recolorea los párrafos visibles y mantiene la relación análoga entre original y traducción.
- La edición por doble clic admite hasta **5 px** de movimiento desde el primer clic y se abre al soltar el segundo. Al superar esa distancia, el gesto conserva la selección de texto por arrastre.

### Auto ID y traducción

- **Ajustes → Accesibilidad → Método de detección por voz** permite cambiar de método sin reiniciar Terpi. El modelo de voces de Vosk es una descarga opcional y funciona localmente.
- **Cambio de voz** solicita otra comprobación de idioma al detectar una voz distinta. **Voces recurrentes** usa asociaciones anónimas de voz e idioma durante la sesión para ayudar a confirmar un cambio. **Diarización en directo** agrupa voces por turnos y puede separar hablantes que usan el mismo idioma. Esta última opción funciona con turnos sucesivos y deja sin resolver las voces superpuestas.
- Los tres métodos complementan Auto ID. El cambio de idioma sigue requiriendo confirmación de VoxLingua. La rapidez y la tasa de cambios falsos en conversaciones reales quedan por medir.
- Argos usa los recursos preparados de Stanza desde el disco, sin intentar actualizarlos al traducir. Esto corrige el fallo recurrente de traducción que se observó al actualizar esos archivos. La guía incluye la preparación para instalaciones nuevas.

## v1.2.0-j4three6.3

### Colores por bloque

- El nuevo ajuste **Ajustes → Apariencia → Colores por bloque** alterna entre tres tonos cercanos al color de cada idioma para distinguir párrafos consecutivos.
- La secuencia avanza por separado en inglés y en español. Cada traducción usa el tono correspondiente de una paleta análoga al color del original. En **Vistas separadas**, ese color también identifica el encabezado del cuadro de traducción.
- El modo se puede activar o desactivar en el momento y se guarda para el próximo arranque. El color de la selección conserva prioridad sobre los tonos del texto.

### Copia directa

- El **clic derecho** copia el texto seleccionado directamente al portapapeles. Si no hay selección, el portapapeles queda intacto.
- Se retiró el menú contextual de edición. El **doble clic inmóvil** sigue abriendo el editor directamente sobre el párrafo.

## v1.2.0-j4three6.2

### Vistas y atajos

- **F1** activa **Vista única**. **F3** activa **Vista dividida**, con cada original junto a su traducción. **F4** activa la nueva opción **Vistas separadas**.
- **Vistas separadas** muestra cuatro cuadros independientes. Uno para el original inglés, uno para su traducción al español, uno para el original español y uno para su traducción al inglés. Las correcciones de un original siguen actualizando su traducción en el cuadro correspondiente.
- El selector de vista permite elegir directamente cualquiera de los tres modos. Terpi guarda la última vista utilizada y recupera las preferencias de vista de versiones anteriores.
- **F2** queda como único atajo de **Limpiar**. Borra la conversación y el turno en curso, incluso con los controles ocultos. **F10** queda libre.

### Reordenamiento y orientación

- En **Vista dividida** y **Vistas separadas**, mantén **Ctrl** y arrastra un cuadro con el **clic izquierdo**. El cuadro se mueve con el ratón y los demás se recolocan con una transición durante el arrastre, al estilo de Glass Interpreter.
- Terpi guarda el orden por separado en cada vista. En **Vista dividida** también sigue disponible **Intercambiar lados**.
- Solo en **Sin bordes**, las vistas de varios cuadros cambian de orientación al redimensionar la ventana. Se muestran lado a lado cuando la ventana es más ancha que alta y se apilan cuando es más alta que ancha. Con el marco de Windows se mantienen lado a lado.

Se verificaron los tres modos, los atajos F1–F4, que F10 queda libre, la retraducción en cuadros separados, el arrastre en vista dividida y separada, y la orientación automática al redimensionar.

## Terpi-Fork-J4three6 v1.2.0-j4three6.1

Registro acumulado de cambios desde [Terpi v1.2, commit 4a6e558](https://github.com/fizzyrox00-art/transcriptor-for-terps/commit/4a6e5586a88c47e2c75bb6c0aaa9c85d402de973). Esta versión reúne la personalización inicial y los ajustes posteriores al primer envío del fork.

### Transcripción, turnos y traducción

- Los fragmentos de Vosk se acumulan en un párrafo continuo. Cada turno original lleva una sola marca de tiempo `HH:MM:SS`, tomada al comenzar la voz. Se retiraron los prefijos «Rep» y «Lep». La traducción aparece debajo del original, sin marca de tiempo, al cerrarse el turno.
- Auto ID cierra el turno si confirma un cambio de idioma. El silencio también cierra el turno y funciona con Auto ID desactivado. El ajuste **Silencio para cerrar (s)** admite de 1 a 30 segundos, empieza en 5 y se guarda. Está dentro del bloque de controles plegables.
- El cierre por silencio termina de procesar el audio pendiente y usa el mismo filtro que los resultados en vivo. El filtro descarta resultados de baja confianza y partículas aisladas como «the» o «el». Respuestas breves como «yes» y «sí» pasan el filtro, al igual que frases que contienen artículos.
- Auto ID conserva hasta 8 segundos de audio del turno, incluidas unas décimas previas a la detección de voz cuando están disponibles. Una detección dudosa espera otra muestra de voz y el texto candidato queda oculto mientras se decide. Al confirmar el cambio, Terpi vuelve a decodificar el audio conservado para intentar recuperar las primeras palabras en el idioma correcto.
- Auto ID distingue inglés y español. Dos hablantes que usan el mismo idioma se separan por la pausa. Una palabra aislada o un cambio sin una pausa detectable pueden seguir siendo ambiguos.
- **Limpiar (F10)** borra ambos paneles, los turnos en curso y el audio que ya estaba en cola. F10 también funciona con los controles ocultos. Se conservó F2 como atajo anterior.

### Lectura, diseño y edición

- La vista dividida agrupa por idioma de origen. En un lado se ve el original en inglés con su traducción al español y en el otro el original en español con su traducción al inglés. **Intercambiar lados** mueve ambos pares. Se puede volver a la vista única y Terpi recuerda la disposición.
- Los controles arrancan plegados. En modo normal, **Mostrar controles** vuelve a desplegarlos. Ajustes funciona en paralelo con la ventana principal y se puede regresar a una ventana de Ajustes que ya está abierta.
- **Ctrl + rueda** cambia el tamaño del texto, al igual que el control de tamaño en Ajustes. **Alt + rueda** y **Ajustes → Tipografía → Interlineado** permiten ajustar el espacio entre renglones de 0 a 24 px. La separación vertical entre un original y su traducción es la misma que entre esa traducción y el siguiente original, incluso al cambiar de idioma.
- **Ajustes → Apariencia → Colores de selección** permite cambiar por separado el fondo del resaltado y el color de las letras seleccionadas. Se aplica en ambos paneles, en el editor directo y en la vista previa. El tamaño, interlineado y colores se guardan.
- El editor de párrafos terminados empezó como un diálogo y se reemplazó por edición directa. Se abre al soltar el segundo clic si el puntero permaneció quieto. Si se mantiene presionado ese segundo clic y se arrastra, sigue funcionando la selección por palabras. El menú contextual también abre la edición directa.
- Al hacer clic fuera de un párrafo en edición, se guarda la corrección, se conserva su hora original y se vuelve a traducir si Traducción está activa. **Esc** descarta la edición. Las traducciones pendientes de revisiones anteriores se ignoran para que un resultado tardío no sobrescriba la corrección.

### Desplazamiento

- Cada panel sigue el texto nuevo si la vista está a **24 px o menos** del fondo. A partir de 25 px, conserva el punto de lectura hasta que el usuario vuelve a la zona de seguimiento. En vista dividida cada panel mantiene su propia posición.
- Con un clic breve de la rueda, mover el ratón arriba o abajo desplaza el panel. Un clic izquierdo termina ese modo. Mantener presionada la rueda mientras se mueve el ratón desplaza al doble de velocidad y se detiene al soltarla.
- **Re Pág** y **Av Pág** avanzan por páginas. **Inicio** y **Fin** llevan al principio y al final. Estos controles funcionan también con la barra de desplazamiento oculta.

### Ventana sin bordes

- **Mostrar controles → Sin bordes** o **F11** quitan el marco de Windows. El modo compacta los márgenes y oculta los títulos de idioma, las barras de desplazamiento y el botón flotante **Mostrar controles**, tanto en vista única como dividida.
- El borde superior sirve para mover la ventana. Los laterales, el borde inferior y las esquinas inferiores sirven para redimensionarla. **Esc** o **F11** devuelven el marco. **Alt + F4** cierra la aplicación.
- Terpi guarda el modo, el tamaño y la posición al cerrar, y los restaura al volver a abrir. El alto mínimo distribuido es **144 px** en ambos modos. Se puede personalizar mediante `ALTURA_MINIMA_VENTANA` en `terpi/Terpi.py`. Windows puede ampliar el tamaño al devolver su marco desde la altura mínima.

### Arranque, recursos e instalación

- **Ligero** es el perfil Vosk predeterminado en instalaciones nuevas. **Completo** conserva los modelos originales y se puede elegir para el siguiente arranque. Terpi evita reinstalar los paquetes Argos de la misma versión, prepara la primera traducción cuando se necesita y evita inicializar dos veces los reconocedores al abrir la captura.
- **Recursos (F9)** muestra el tiempo de arranque, CPU del proceso, RAM actual, pico de RAM e hilos. En una prueba local, el tiempo hasta abrir la captura pasó de **84 a 12 s** y la RAM en ese punto de **8,7 GiB a 888 MiB**. La comparación incluye el cambio de modelos completos a ligeros y las optimizaciones de arranque.
- Los lanzadores de Windows usan Python local con Tkinter y redirigen modelos instalados, ajustes, cachés y temporales a la carpeta de instalación. El lanzador gráfico abre Terpi sin consola y el archivo CMD permite ver errores. Se añadieron versiones de dependencias comprobadas y una guía para preparar los modelos.
- Vosk transcribe localmente y Argos Translate traduce localmente. La preparación documentada usa el paquete español → inglés 1.0 porque el 1.9 devolvió texto repetido en la prueba. Silero detecta voz, VoxLingua clasifica el idioma y el puntuador utiliza su caché local.
- El release incluye el código fuente y sus lanzadores de Windows. Python y los modelos se descargan aparte con la [guía de instalación](https://github.com/J4three6/Terpi-Fork-J4three6/blob/v1.2.0-j4three6.1/INSTALAR-TERPI.md).
