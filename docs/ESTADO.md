# ESTADO: python-youtube-reader

Archivo de estado para Jimmy. Diseño en `docs/design.md`; plan aprobado el 2026-12-09 en
`~/.claude/plans/dapper-swimming-swing.md`.

## Para retomar en otra sesión (actualizado 2026-12-09)

- **Primera lectura real con Decodo hecha (2026-12-09, en esta Mac con Python 3.15.2):** "Me at the zoo" (`jNQXAC9IVRw`), 2 peticiones, resumen en español en ~21 s con el modelo ya cargado en ~8 s; la segunda lectura salió de la caché con gasto 0 y `youtube-reader usage` coincide. Las respuestas reales están recortadas en `tests/fixtures/decodo_*.json` y coinciden con lo que asumía el parser de metadatos. Dos arreglos salieron de ahí, cada uno con su test: (1) la transcripción pegaba el final de una línea con el comienzo de la siguiente ("elephantsthe"): ahora los eventos se separan con un espacio; (2) con "parte 1 de 1" y sin duración, el modelo decía que el clip era "parte de un video más largo": ahora el prompt lleva `Duración:` y dice "transcripción completa" cuando hay un solo bloque.
- **Google sigue sin probar:** `YOUTUBE_READER_GOOGLE_API_KEY` está vacía en el `.env`. Tampoco se ha probado una pista automática (`auto_generated`) de Decodo ni un video largo.
- Todo el código está escrito y probado. 154 tests pasan; `ruff check .` y `mypy app` limpios. Subido a https://github.com/zinuhe/python-youtube-reader (commit `1f7817f`, rama `main`, cuenta personal zinuhe por el alias SSH `github-personal`). Regla de Jimmy: commit y push solo cuando lo pide; sin `Co-Authored-By: Claude`.
- **Siguiente paso:** poner `YOUTUBE_READER_GOOGLE_API_KEY` (Google Cloud Console, YouTube Data API v3) y leer un video corto con Google (2 unidades); guardar las respuestas recortadas en `tests/fixtures/` y ajustar `app/providers/google.py` si difieren. Después, un video en español con subtítulos automáticos y uno largo con Decodo, midiendo el tiempo.
- Nunca leer ni imprimir el `.env`; en comandos usar variables.

## Estado actual

- Proveedores: `app/providers/google.py` (videos.list + commentThreads.list, 2 unidades) y `app/providers/decodo.py` (`youtube_metadata` + `youtube_subtitles`, 2 peticiones; sin transcripción solo 1).
- Los campos de Decodo salen de su documentación (`help.decodo.com`, metadata: `content.results.{title, uploader, description, upload_date, duration, view_count, like_count, comment_count, thumbnails, is_transcript_available, user_subtitle_languages, generated_subtitle_languages}`) y de una respuesta real de subtítulos grabada en review-finder (`content.auto_generated.<idioma>.events[].segs[].utf8`). La página de subtítulos de Decodo está marcada como obsoleta (migración a la Web Scraper API): si el sondeo falla ahí, revisar `https://help.decodo.com/docs/web-scraping-api-migration-guide`.
- Gasto: `UsageLedger` por proveedor (`~/.youtube-reader/usage-<proveedor>.json`): Decodo por mes UTC, Google por día de America/Los_Angeles. Una respuesta de error de Google cuenta 1 unidad salvo los errores de cuota; una tarea fallida de Decodo no se cobra. Es un conteo local.
- Web: `youtube-reader web` (127.0.0.1:8766), sin JavaScript. Revisada en el navegador (modo oscuro): formulario y error por clave faltante. **No se ha visto aún el resultado con datos reales.**
- Ollama se comprueba antes de llamar al proveedor (no gasta cuota si está apagado). Caché de 7 días por proveedor y video; las lecturas incompletas no se guardan.
- Mutaciones: 20 cambios al código (clave en la URL, topes, cobro de fallos, `Host`, `Origin`, escapado, unión de lotes, valla de datos, orden de preflight, etc.) hacen fallar al menos un test cada uno.

## Decisiones

- Google = metadatos + descripción + comentarios principales (la API no da transcripciones sin OAuth). Decodo = transcripción.
- Gasto = cuota usada, no dinero. Monid y los modelos Gemma multimodales se dejaron fuera de la v1 (Monid cuesta por llamada; Gemma por Ollama no está confirmado y exigiría descargar el video).
- FastAPI + Jinja2; código copiado de review-finder, no importado.

## Pendiente

- Sondeo real y fixtures grabadas (arriba).
- Probar un video largo (varios lotes) y medir el tiempo con `qwen3:14b-16k`.
- Aviso de pytest: `coroutine ... was never awaited` en `tests/test_web.py` al recolectar basura; viene de pydantic-ai al abortar una corrida en los tests de fallo, no del código de la app. Revisar si molesta.
- Opcional más adelante: tercer proveedor (Monid), modo visual con Gemma, subir el límite de comentarios.
