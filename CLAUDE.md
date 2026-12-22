# Sara

Asistente académico de quiosco universitario (RAG); el avatar del quiosco es un cliente
Unity aparte. Backend FastAPI + PostgreSQL + Qdrant + Ollama,
frontend Angular 20. Las reglas generales de desarrollo están en el CLAUDE.md global;
aquí solo va lo propio de este repo.

## Configuración

Todo sale de `backend/app/core/config.py` vía `.env`. Hay dos clases de ajuste y
conviene no confundirlas.

**Acordados por el proyecto.** Cambiarlos afecta a todos: hay que hablarlo antes.

| Ajuste | Valor |
|---|---|
| Modelo de embeddings | `bge-m3` (1024 dimensiones) |
| Reranker | `jinaai/jina-reranker-v2-base-multilingual` (FastEmbed), 20 candidatos |
| Colección Qdrant | `documents` |
| Chunking | 1000 caracteres, 200 de solape |
| Prefijo de API | `/api` (`/health` va en la raíz) |

El modelo de embeddings y sus dimensiones son los más rígidos: cambiarlos invalida
la colección entera y obliga a reindexar.

**Locales de cada máquina.** No documentar aquí su valor: cada quien corre el modelo
de Ollama que tiene descargado y anotarlo provoca ediciones cruzadas de este archivo.

| Ajuste | Cómo consultar el que está activo |
|---|---|
| `LLM_MODEL` (modelo de chat) | `python -c "from app.core.config import settings; print(settings.LLM_MODEL)"` desde `backend/` |
| Modelos disponibles en la máquina | `ollama list` |

Antes de dar por hecho un modelo, comprobarlo: pedirle a Ollama uno que no está
descargado devuelve **404**, no un error legible.

## Estado del código

Implementado: `chunker`, `pdf_parser` (PyMuPDF), `ocr` (EasyOCR, solo en páginas sin capa
de texto), `embedding_service` (Ollama `/api/embed`), `qdrant_service`, `indexer`,
`retriever`, `reranker`, `llm_service`, `prompt_builder`, y las rutas `health`, `chat`,
`search`, `documents`, `prompts`.

Esqueleto pendiente — no tratarlo como código roto: `documents/pdf_loader.py`.

El OCR se precarga en el `lifespan`: sus modelos son ~100 MB que se descargan la primera
vez, y pagarlo en el arranque evita que el primer PDF escaneado se procese vacío.

## Prompts del sistema

El prompt por defecto vive en `rag/prompt_builder.py` (`SYSTEM_PROMPT_TEMPLATE`),
versionado en git. Las variantes que se crean desde la UI viven en la tabla
`prompt_templates` y se identifican por `code`. Reglas del diseño:

- Sin variante activa —o al borrar la activa— el sistema cae al prompt del repositorio.
  Nunca hay un estado sin prompt, y `code = "default"` está reservado.
- Las variantes escriben `{no_answer}` en lugar de copiar la frase de fallback:
  `render_system_prompt()` la sustituye al construir el prompt. Así cambiar
  `NO_ANSWER_MESSAGE` no deja prompts guardados instruyendo la frase antigua.
- `/chat` usa la variante activa; `/search` acepta `prompt_code` para probar otra en
  una consulta suelta sin tocar la que el sistema tiene en uso.
- Con una variante activa, la variante responde el camino institucional **y la charla**
  (presentaciones, agradecimientos); sin variante, la charla usa `SMALLTALK_PROMPT`.
- El saludo del primer turno es siempre del código, con el perfil, y nunca del modelo:
  un primer mensaje que solo saluda recibe el saludo y "¿Cómo te llamas?" sin llamar al
  LLM; si trae pregunta, el saludo va delante de la respuesta. Las variantes no deben
  escribir reglas de saludo: con ellas llama3.1:8b saludaba y no respondía la pregunta.
- Una fecha del calendario sin periodo (primer/segundo semestre, intersemestral) o sin
  modalidad (presencial/virtual) la aclara `rag/calendar_clarifier.py` con textos fijos
  antes de llamar al modelo, y une la respuesta con la pregunta original. No pedirlo en
  el prompt: el modelo no seguía los pasos y elegía un periodo cualquiera. El año sale de
  la fecha de hoy ("primer semestre" en diciembre de 2026 → 2027A), salvo que el
  estudiante lo diga: el calendario trae dos "primer semestre" (2027A y 2028A). En la
  matrícula de un semestre también se aclara el tipo (ordinaria/extraordinaria, al
  100%/parcial), cada pregunta una sola vez; lo que siga abierto ("todas", "no sé") se da
  completo. La pregunta al modelo nombra los tipos elegidos: lo que el estudiante contesta
  no está en la pregunta original, y sin nombrarlo el modelo daba otro tipo.
- Resuelta la pregunta, el modelo solo ve las líneas del calendario de ese periodo y esa
  modalidad (`relevant_context`): con todo a la vista tomaba la línea vecina. Lo que el
  calendario deja sin fecha (parciales virtuales) se responde con la línea del documento,
  y lo que no trae (vacaciones de fin de año, festivos) con un texto fijo: el modelo
  inventaba fechas en los dos casos. Lo mismo un año que el calendario no tiene ("segundo
  semestre de 2026"): con líneas de otro año, el modelo le cambiaba el año a una fecha.
  Medicina sigue el calendario general salvo quinto y sexto año, que tienen el suyo.
- Una pregunta por un día o un mes ("¿el 20 de julio hay clase?", "¿qué hay en febrero?")
  la responde `rag/calendar_days.py` sin modelo: lee todas las líneas "Calendario …" de
  Qdrant y compara los rangos con la fecha. El modelo daba un "no" con una razón inventada.
  Depende del formato de esas líneas ("Calendario 2027A (…), pregrado presencial – Actividad:
  fecha"): si se reindexa el calendario con otro formato, este camino deja de responder.

`/search` con `generate: true` devuelve además la respuesta del LLM y `timings` con el
coste de cada etapa por separado. La recuperación domina el gasto (el cross-encoder
sobre 20 candidatos en CPU), no la generación.

## Skills disponibles en este repo

Están en `.agents/skills/` (con junctions en `.claude/skills/`) y versionadas en
`skills-lock.json`. Usar la que corresponda al dominio antes de improvisar:

| Tarea | Skill |
|---|---|
| Rutas, dependencias, Pydantic, SSE/streaming en FastAPI | `fastapi` |
| Resultados de búsqueda malos, medir recall@k, híbrida, reranking, golden set | `qdrant-search-quality` |
| Loaders, splitters, embeddings, vector stores de LangChain | `langchain-rag` |
| Estado reactivo en Angular: `signal()`, `computed()`, `linkedSignal()`, `effect()` | `angular-signals` |
| Fundamentos de interfaz y movimiento (springs, interrumpibilidad, materiales) | `apple-design` |
| Auditar el movimiento existente y planificar mejoras | `improve-animations` |
| Revisar animaciones contra estándares y dar veredicto | `review-animations` |
| Prototipar una interacción antes de implementarla | `prototype` |
| Elegir librería de UI | `pick-ui-library` |

## Grafo de conocimiento

Existe `graphify-out/graph.json` (718 nodos, 1095 aristas). Para preguntas de arquitectura,
"qué usa qué" o "dónde vive esto", consultarlo primero con `graphify query "<pregunta>"`
antes de rastrear con Grep/Read: es más barato y ya está construido. Leer archivos solo
para el detalle exacto que el grafo ya localizó.

Reconstruir con `graphify update .` (solo código: determinista, sin coste de tokens).
`.graphifyignore` excluye `.agents/` y `.claude/`; no quitar esa exclusión: la prosa de las
skills gasta tokens de extracción semántica e inventa comunidades ajenas al proyecto.

## Comandos

```bash
# backend (desde backend/)
uvicorn app.main:app --reload --no-access-log
alembic upgrade head          # tras un pull: la 0002 crea prompt_templates

# tests (desde backend/)
pytest                          # unitarios, sin servicios levantados
python -m evaluation.evaluate   # recall@k y MRR; exige Qdrant, Ollama y documentos indexados
python -m evaluation.evaluate_routing   # aciertos del router; exige Ollama. Iterar con
                                        # routing_cases.json; routing_holdout.json es reservado

# frontend (desde frontend/)
npm start

# qdrant (desde la raíz, una sola vez)
.\scripts\setup-qdrant.ps1

# alternativa: todo en contenedores (desde la raíz), con Ollama en el host
docker compose up --build
```
