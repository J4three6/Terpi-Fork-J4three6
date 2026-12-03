# Cambios de Terpi-Fork-J4three6

Fork de Terpi v1.2 a partir del [commit 4a6e558](https://github.com/fizzyrox00-art/transcriptor-for-terps/commit/4a6e5586a88c47e2c75bb6c0aaa9c85d402de973).

## Lectura y transcripción

- Una marca de tiempo al inicio de cada intervención. Las traducciones aparecen sin hora y se quitaron los prefijos «Rep» y «Lep».
- Los fragmentos de Vosk se acumulan en un mismo párrafo. El turno se cierra cuando Auto ID confirma un cambio de idioma o se cumple el tiempo de silencio. El control visible en la ventana principal admite de 1 a 30 segundos y empieza en 5.
- La vista dividida pone la transcripción inglesa y su traducción al español en una columna, y la transcripción española y su traducción al inglés en la otra. Se puede intercambiar los lados y volver a la vista única.
- El desplazamiento sigue la conversación al estar al fondo y conserva la posición si se sube a leer. Cada columna se desplaza de forma independiente.
- El zoom del texto funciona con Ctrl + rueda. En Apariencia se pueden elegir por separado el fondo y el color de las letras seleccionadas.
- La ventana principal sigue disponible mientras Ajustes está abierto. Al arrancar se muestran la transcripción y el control de silencio, con los demás controles plegados.

## Corrección de texto y reconocimiento

- Los párrafos terminados se pueden editar directamente en su sitio. El editor se abre al soltar el segundo clic si el puntero se mantuvo quieto. Mantener presionado el segundo clic y arrastrar conserva la selección por palabras.
- Al hacer clic fuera se guarda el cambio y se vuelve a traducir el texto cuando Traducción está activada. Esc descarta la edición. Se conserva la hora inicial y se ignoran las traducciones pendientes de revisiones anteriores.
- El reconocimiento en vivo y el cierre por silencio comparten el filtro de baja confianza y de partículas que aparecen aisladas, como «the».
- Auto ID conserva hasta ocho segundos de audio de la intervención, incluidas unas décimas previas a la detección de voz cuando están disponibles. Con evidencia dudosa espera otra muestra de voz, oculta el borrador provisional y, si confirma un cambio, vuelve a decodificar el audio conservado en el idioma detectado.
- El cambio automático distingue idiomas. Si ambos interlocutores hablan el mismo idioma, la separación de turnos depende del silencio. La traducción se prepara cuando se cierra el turno.

## Arranque y distribución

- El perfil Ligero de Vosk es el predeterminado para instalaciones nuevas. En Recursos se puede elegir Completo para el siguiente arranque. Terpi evita reinstalar un paquete Argos ya presente con la misma versión y prepara la primera traducción cuando se necesita.
- El panel Recursos (F9) muestra CPU del proceso, RAM actual y máxima, hilos y tiempo de arranque. En una prueba local, la captura quedó lista en 12 s y usó 888 MiB, frente a 84 s y 8,7 GiB en la versión anterior. La medición compara el perfil Ligero y las optimizaciones de arranque con la versión anterior y sus modelos completos.
- Los lanzadores de Windows usan un Python local y concentran configuración, modelos, cachés y temporales bajo la carpeta de instalación. El lanzador gráfico abre Terpi sin consola y el archivo CMD sirve para diagnosticar errores.
- La transcripción y la traducción funcionan localmente. La [guía de instalación](INSTALAR-TERPI.md) identifica las dependencias y los modelos que se descargan aparte.
