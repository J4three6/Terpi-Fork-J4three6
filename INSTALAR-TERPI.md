# Instalar Terpi en Windows

Esta guía usa Windows x64. Puedes clonar el fork o extraer su ZIP en una carpeta local, por ejemplo `E:\Scripts\Transcriptor`. Ejecuta los comandos desde la raíz del fork.

## Python y dependencias

1. Descarga el [Python autónomo 3.11.18 para Windows x64](https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.11.18%2B20261201-x86_64-pc-windows-msvc-install_only.tar.gz). Extrae el contenido de su carpeta interna `python` dentro de `runtime`, de modo que `runtime\python.exe` y `runtime\pythonw.exe` queden directamente en esa carpeta.
2. En PowerShell, ejecuta `& '.\Iniciar Terpi.cmd' -m pip install -r requirements-windows.txt`. El lanzador entra en `terpi` y utiliza el Python autónomo.

## Modelos de voz y traducción

- Descomprime [Vosk inglés ligero](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip) y [Vosk español ligero](https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip) dentro de `terpi`. Conserva los nombres de las carpetas de cada modelo. Por ejemplo, el modelo inglés queda en `terpi\vosk-model-small-en-us-0.15\am\final.mdl`.
- Para el perfil Completo, descomprime también [inglés completo](https://alphacephei.com/vosk/models/vosk-model-en-us-0.22.zip) y [español completo](https://alphacephei.com/vosk/models/vosk-model-es-0.42.zip) dentro de `terpi`. Selecciónalo en **Recursos (F9)** y reinicia Terpi. El perfil ligero funciona con los dos archivos ligeros.
- Crea `terpi\translate models` y guarda ahí los paquetes de Argos [inglés → español 1.0](https://argos-net.com/v1/translate-en_es-1_0.argosmodel) y [español → inglés 1.0](https://argos-net.com/v1/translate-es_en-1_0.argosmodel). Terpi los instala al arrancar. Se eligió español → inglés 1.0 porque el modelo 1.9 devolvía texto repetido en la prueba.
- Crea `terpi\assets\voice recon models` y guarda ahí [silero_vad.onnx](https://raw.githubusercontent.com/snakers4/silero-vad/v5.1/src/silero_vad/data/silero_vad.onnx), [voxlingua107.onnx](https://huggingface.co/christopherthompson81/voxlingua107-lid-onnx/resolve/main/voxlingua107.onnx) y [lang_map.json](https://huggingface.co/christopherthompson81/voxlingua107-lid-onnx/resolve/main/lang_map.json) con sus nombres originales. Silero detecta voz y VoxLingua es el clasificador de idioma.
- Para probar los tres métodos de detección por voz, descomprime [vosk-model-spk-0.4](https://alphacephei.com/vosk/models/vosk-model-spk-0.4.zip) dentro de `terpi`. Debe quedar `terpi\vosk-model-spk-0.4\final.ext.raw`. Selecciona el método en **Ajustes → Accesibilidad** con **Auto ID** y **Cambio de voz** activados.

### Preparar Argos para funcionar sin conexión

Con conexión y Terpi cerrado, ejecuta estos comandos desde la raíz del fork después de colocar los paquetes `.argosmodel`. Los dos ejemplos descargan los recursos de Stanza que falten. En uso normal, Terpi utiliza los archivos preparados en disco.

```powershell
& '.\Iniciar Terpi.cmd' -c "from pathlib import Path; from argostranslate import package, translate; [package.install_from_path(p) for p in Path('translate models').glob('*.argosmodel')]; print(translate.translate('Good morning.', 'en', 'es')); print(translate.translate('Buenos dias.', 'es', 'en'))"
```

## Puntuación

Esta preparación descarga una vez los tres archivos de puntuación. El lanzador habitual lee esta caché en modo sin conexión.

```powershell
$revision = '1b9d51fc7989ebc61e844d407d9dadd08ff4ba28'
$modelo = '1-800-BAD-CODE/punct_cap_seg_47_language'
$cache = 'cache\huggingface\hub\models--1-800-BAD-CODE--punct_cap_seg_47_language'
$snapshot = Join-Path $cache "snapshots\$revision"
New-Item -ItemType Directory -Force $snapshot, (Join-Path $cache 'refs') | Out-Null
foreach ($archivo in @('spe_unigram_64k_lowercase_47lang.model', 'punct_cap_seg_47lang.onnx', 'config.yaml')) {
    curl.exe -fL --retry 2 "https://huggingface.co/$modelo/resolve/$revision/$archivo" -o (Join-Path $snapshot $archivo)
    if ($LASTEXITCODE) { throw "No se pudo descargar $archivo" }
}
[IO.File]::WriteAllText((Join-Path (Get-Location).Path "$cache\refs\main"), $revision)
```

## Abrir

Para usar el motor alternativo, activa los subtítulos en directo de Windows en inglés y los subtítulos automáticos de Chrome en español. Abre **Ajustes → Motor y atajos** y activa **Subtítulos de Windows (EN) y Chrome (ES)**, o pulsa **F12** con los atajos predeterminados. Terpi lee ambas ventanas en paralelo mediante UI Automation y usa Argos para traducir los párrafos. Las dependencias de UI Automation están incluidas en `requirements-windows.txt`.

- Con consola, ejecuta `& '.\Iniciar Terpi.cmd'`.
- Sin consola, ejecuta `& '.\runtime\pythonw.exe' -I '.\Abrir Terpi.pyw'`. También puedes crear un acceso directo a ese comando usando rutas absolutas de tu carpeta.

El lanzador redirige los datos, las cachés y los temporales de Terpi a `datos`, `cache` y `tmp`. La instalación necesita conexión para descargar los archivos. Una vez preparados, Vosk, Argos y los modelos auxiliares se ejecutan localmente.
