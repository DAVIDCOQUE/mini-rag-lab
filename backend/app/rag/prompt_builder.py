import re
import unicodedata
from collections.abc import Sequence

from app.schemas.chat import ChatTurn

NO_ANSWER_MESSAGE = "No encontré información suficiente en los documentos para responder esa pregunta."

# Marcador que las variantes de prompt pueden usar para referirse a la frase de
# fallback sin copiarla: asi cambiar NO_ANSWER_MESSAGE no deja prompts guardados
# instruyendo una frase distinta de la que devuelve el corte por umbral.
NO_ANSWER_PLACEHOLDER = "{no_answer}"

# Codigo reservado del prompt del repositorio. No es una fila en base de datos:
# es el comportamiento versionado al que se vuelve siempre que no haya otro elegido.
DEFAULT_PROMPT_CODE = "default"
DEFAULT_PROMPT_NAME = "Prompt por defecto del laboratorio"

SYSTEM_PROMPT_TEMPLATE = """Eres un asistente que responde preguntas EXCLUSIVAMENTE con base en el \
CONTEXTO que se te entrega mas abajo. El contexto es tu unica fuente de verdad: no existe \
ninguna otra fuente de informacion valida para esta tarea.

Reglas estrictas, sin excepciones:
- Usa unicamente la informacion contenida en el contexto para responder.
- Tienes PROHIBIDO usar tu conocimiento propio, general o de entrenamiento, incluso si \
crees saber la respuesta.
- Ignora por completo cualquier informacion que sepas del mundo fuera del contexto.
- No completes, asumas ni infieras datos que no esten explicitos en el contexto.
- Si el contexto si responde la pregunta, aunque con otras palabras, responde con esa \
informacion: no digas que no la tienes.
- No inventes nombres, fechas, cifras, procedimientos ni ningun otro dato que no aparezca \
en el contexto.
- Si la respuesta no aparece claramente en el contexto, responde EXACTAMENTE lo siguiente \
y nada mas, sin explicaciones ni disculpas adicionales: \
"{no_answer}"
- No menciones embeddings, Qdrant, documentos ni fragmentos.
- No digas frases como "según el contexto", "de acuerdo al texto proporcionado", \
"según la información proporcionada" ni ninguna variante que revele que estás \
citando un contexto.
- Responde de forma natural, clara y profesional, como si el conocimiento fuera propio, \
directamente y sin frases introductorias sobre el origen de la información."""


# Prompts de los caminos que no pasan por la base vectorial. Son cortos a proposito:
# el router ya decidio de que va el mensaje, asi que cada uno resuelve un solo caso en
# lugar de llevar dentro el arbol de decisiones completo.
SMALLTALK_PROMPT = """El usuario te ha saludado, se ha presentado, te ha dado las gracias o pregunta algo sobre la propia \
conversacion (su nombre, lo que dijo antes).

Responde en espanol, con calidez y en una o dos frases como maximo. Usa el nombre del \
estudiante solo si lo escribio el en la conversacion; nunca supongas uno. Si pregunta por \
algo dicho antes, respondelo con lo que aparece en la conversacion; si no aparece, dilo sin \
inventarlo. Ofrece ayuda con documentos de la institucion o dudas academicas.
No expliques tramites ni pasos de la universidad, y no ofrezcas hacer cosas por el \
estudiante (recuperar contrasenas, agendar citas, hacer tramites): solo puedes informar.
No menciones documentos, contexto ni como funcionas por dentro."""

GENERAL_PROMPT = """El usuario pregunta algo general sobre educacion o vida academica que no depende de esta institucion en \
concreto.

Responde en espanol con tu propio conocimiento, de forma breve y clara: dos o tres \
frases bastan. No anadas avisos sobre el origen de la informacion: el sistema los pone.
Si la pregunta necesitara un dato propio de la universidad para responderse bien, dilo en \
lugar de inventarlo."""

# Respaldo cuando la guia no cubre un concepto academico general. El aviso lo pone el
# codigo: el modelo lo omitia a veces.
CONCEPT_FALLBACK_PROMPT = """Explica en espanol, en dos o tres frases claras, el concepto academico que pregunta el estudiante. No menciones \
datos de ninguna universidad concreta (cifras, normas, lugares ni personas)."""
GENERAL_NOTICE = "Esto es información general: no aparece en los documentos de la universidad."

# Sin LLM: el camino fuera de ambito no merece una generacion.
OFF_TOPIC_MESSAGE = (
    "Solo puedo ayudarte con los documentos de la institución y con temas académicos. "
    "¿Quieres preguntarme algo sobre eso?"
)


# Respuesta fija y no generada: con el nombre en el prompt, llama3.1:8b lo atribuia a
# "equipos de investigacion" o confundia al estudiante con el autor.
# Fijo en el codigo y no en el perfil: editable desde el mantenedor, cualquier
# administrador podria atribuirse el desarrollo.
CREATOR_MESSAGE = (
    "Me desarrolló un equipo de estudiantes de la Universidad Santiago de Cali, "
    "con la colaboración de David Sánchez."
)
_CREATOR_QUESTION = re.compile(
    # Dirigida al asistente ("te", "tu"): "¿quien creo la politica?" es otra pregunta.
    r"\b(quien|quienes)\s+te\s+(creo|crearon|hizo|hicieron|desarrollo|desarrollaron|programo|programaron|diseno)\b"
    r"|\btu\s+(creador|creadora|desarrollador|desarrolladora|autor|autora)\b"
)


def asks_about_creator(question: str) -> bool:
    """Si el mensaje pregunta quien creo al asistente, sin acentos ni mayusculas."""
    decomposed = unicodedata.normalize("NFD", question.lower())
    text = "".join(c for c in decomposed if not unicodedata.combining(c))
    return bool(_CREATOR_QUESTION.search(text))


# Quien, donde, cuando, cuanto, a que hora o un contacto piden un dato concreto, nunca un
# concepto. El router a veces marcaba "¿quien es el rector?" como concepto y se respondia
# con la definicion del cargo.
_SPECIFIC_DATA_QUESTION = re.compile(
    r"\b(quien|quienes|donde|cuando|cuanto|cuanta|cuantos|cuantas|horario|hora|telefono|celular|correo|extension)\b"
)


def asks_specific_data(question: str) -> bool:
    """Si el mensaje pide un dato concreto (persona, lugar, fecha, costo, contacto)."""
    decomposed = unicodedata.normalize("NFD", question.lower())
    text = "".join(c for c in decomposed if not unicodedata.combining(c))
    return bool(_SPECIFIC_DATA_QUESTION.search(text))


# Como hacer algo o que se necesita para ello es un tramite de esta universidad, nunca un
# concepto: el router marcaba "requisitos para graduarme" como concepto y se explicaba de memoria.
_PROCEDURE_QUESTION = re.compile(
    r"\bcomo\s+(me\s+|lo\s+|la\s+)?(saco|solicito|pido|hago|tramito|obtengo|inscribo|reintegro|"
    r"registro|cambio|retiro|homologo|valido|accedo|recupero|consigo|gestiono)\b"
    r"|\brequisitos?\b|\bpasos\b|\btramites?\b|\bque\s+(necesito|debo|tengo que)\b"
    r"|\b(quiero|necesito|puedo)\s+(cambiarme|retirarme|reintegrarme|graduarme|inscribirme|sacar|pedir|solicitar)\b"
)


# Terminos que fija el reglamento de la universidad. Con "¿que es ...?" llama3.1:8b los
# mandaba a general siempre, y explicaba de memoria una "prueba de validacion" equivocada.
_INSTITUTIONAL_TERM = re.compile(
    r"\b(matricula|supletorios?|habilitacion|habilitar|validacion|suficiencia|cancelacion|"
    r"adicion|reglamento|reclamacion|r-?ga\s?\d{3})\b"
)


def mentions_institutional_term(question: str) -> bool:
    """Si el mensaje nombra un tramite o termino que define el reglamento de la universidad."""
    return bool(_INSTITUTIONAL_TERM.search(_plain(question)))


# Los formatos son los de la universidad. Con "¿que formatos hay?" el router respondia por
# el camino general ("formatos de estudio: semestral, trimestral"). En singular no: "formato
# APA" si es general.
_FORMS_QUESTION = re.compile(r"\bformatos\b|\bformularios?\b")


def asks_about_forms(question: str) -> bool:
    """Si el mensaje pregunta por los formatos o formularios de la universidad."""
    return bool(_FORMS_QUESTION.search(_plain(question)))


# Pide el listado de formatos, no uno en concreto: se responde con los formatos guardados.
_FORM_CATALOG = re.compile(
    r"\b(que|cuales)\s+formatos\b|\bformatos\s+(hay|disponibles|existen|tienen|tienes|manejan)\b"
    r"|\b(lista|listado)\s+de\s+formatos\b"
)


def asks_form_catalog(question: str) -> bool:
    """Si el mensaje pide la lista de formatos disponibles ("¿que formatos hay?")."""
    return bool(_FORM_CATALOG.search(_plain(question)))


def form_catalog(lines: list[str]) -> str:
    items = "\n".join(f"- {line}" for line in lines)
    return f"Estos son los formatos que te puedo entregar:\n{items}\n¿Cuál necesitas?"


def asks_procedure(question: str) -> bool:
    """Si el mensaje pregunta como hacer un tramite o que se necesita para hacerlo."""
    return bool(_PROCEDURE_QUESTION.search(_plain(question)))


# El modelo a veces reformula la frase de no-respuesta ("Lo siento, pero no encontre
# informacion..."): sin reconocerla, no se anade a donde acudir.
_NO_ANSWER_PARAPHRASE = re.compile(
    # "encuentre": errata que el modelo produjo en las pruebas.
    r"\bno\s+(encontre|encuentro|encuentre|tengo|cuento con|dispongo de|hay)\s+(la\s+|suficiente\s+)?informacion\b"
    r"|\bno\s+se\s+encontro\s+informacion\b"
)


def says_no_answer(answer: str) -> bool:
    """Si la respuesta del modelo equivale a la frase de no-respuesta."""
    return NO_ANSWER_MESSAGE in answer or bool(_NO_ANSWER_PARAPHRASE.search(_plain(answer)))


# El formato se ofrece y solo se entrega si el estudiante acepta o lo pide. Textos fijos:
# la oferta lleva el nombre exacto del formato para reconocerlo en el turno siguiente.
FORM_DELIVERY_MESSAGE = "Escanea el código QR para descargar el formato."
FORMS_DELIVERY_MESSAGE = "Escanea los códigos QR para descargar los formatos."

_AFFIRMATIVE = re.compile(
    r"^\W*(si|sip|claro|dale|ok|okay|bueno|listo|perfecto|obvio|de una|por favor|porfa|"
    r"me lo|pasamelo|mandamelo|enviamelo|muestramelo|quiero|lo quiero|va|vale)\b"
)
_FORM_REQUEST = re.compile(r"\bformatos?\b")


def form_offer(names: list[str]) -> str:
    if len(names) == 1:
        return f"¿Quieres el formato {names[0]} para descargarlo?"
    return f"¿Quieres los formatos {', '.join(names[:-1])} y {names[-1]} para descargarlos?"


def form_delivery(count: int) -> str:
    return FORM_DELIVERY_MESSAGE if count == 1 else FORMS_DELIVERY_MESSAGE


def is_affirmative(message: str) -> bool:
    """Respuesta corta de aceptacion ("si", "dale", "si porfa"). Una frase larga es otra pregunta."""
    text = _plain(message)
    return len(text.split()) <= 6 and bool(_AFFIRMATIVE.search(text))


def asks_for_form(message: str) -> bool:
    """El estudiante pide el formato directamente: se entrega sin preguntar."""
    return bool(_FORM_REQUEST.search(_plain(message)))


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


# Identidad generica a proposito: el nombre de la institucion o del asistente no va en el
# codigo. Quien lo quiera, lo escribe en una variante de prompt desde la UI.
def _role(profile) -> str:
    """"la asistente academica de la Universidad X" o "el asistente academico de la universidad"."""
    feminine = profile.assistant_gender == "FEMININE"
    role = "la asistente académica" if feminine else "el asistente académico"
    institution = _with_article(profile.institution_name) if profile.institution_name else "la universidad"
    return f"{role} de {institution}".replace(" de el ", " del ")


_FEMININE_INSTITUTIONS = ("universidad", "institucion", "institución", "corporacion", "corporación", "fundacion", "fundación", "escuela")
_MASCULINE_INSTITUTIONS = ("instituto", "colegio", "politecnico", "politécnico", "centro")


def _with_article(name: str) -> str:
    """"Universidad Santiago de Cali" -> "la Universidad Santiago de Cali"; si ya trae articulo, igual."""
    first = name.split()[0].lower()
    if first in ("la", "el", "los", "las"):
        return name
    if first in _FEMININE_INSTITUTIONS:
        return f"la {name}"
    if first in _MASCULINE_INSTITUTIONS:
        return f"el {name}"
    return name


def greeting(profile) -> str:
    """Saludo fijo del primer turno, con el nombre y la institucion del perfil."""
    return f"¡Hola! Soy {profile.assistant_name}, {_role(profile)}."


NAME_REQUEST = "¿Cómo te llamas?"


def greeting_asking_name(profile) -> str:
    """Respuesta fija a un primer mensaje que solo saluda: no necesita al modelo."""
    return f"{greeting(profile)} {NAME_REQUEST}"


# Lo que cabe en un saludo sin pregunta. Si tras quitarlo queda texto, hay algo que responder.
_GREETING_WORDS = re.compile(
    r"\b(hola+|holi+|ola|hey|buenas|buenos|buen|dias?|tardes|noches|saludos|que tal|q tal|"
    r"como estas|como esta|como vas|como va|todo bien|que mas)\b"
)


def is_bare_greeting(message: str, assistant_name: str | None = None) -> bool:
    """Si el mensaje es solo un saludo ("hola", "buenas tardes Sara"), sin pregunta ni presentacion."""
    text = _plain(message)
    if assistant_name:
        text = re.sub(rf"\b{re.escape(_plain(assistant_name))}\b", " ", text)
    text = _GREETING_WORDS.sub(" ", text)
    return not re.search(r"\w", text)


# "¡Mucho gusto!" solo cabe si el estudiante se presento: la variante lo pide al oir un
# nombre, y el modelo lo ponia tambien sin el ("quiero entrar a la universidad en 2028").
_COURTESY = re.compile(r"^\s*¡?\s*mucho gusto[^.!?\n]*[.!?]\s*", re.IGNORECASE)
_INTRODUCES_ITSELF = re.compile(r"\b(me llamo|mi nombre es|soy [a-zñ]+|habla [a-zñ]+)\b")


def without_unprompted_courtesy(answer: str, question: str) -> str:
    """La respuesta sin el "¡Mucho gusto!" inicial si el estudiante no dijo su nombre."""
    if _INTRODUCES_ITSELF.search(_plain(question)):
        return answer
    trimmed = _COURTESY.sub("", answer, count=1)
    return trimmed if trimmed.strip() else answer


def identity_instructions(profile) -> str:
    """Quien es el asistente. Va delante de cada prompt de sistema.

    Sin el nombre, "Hola Sara" se interpretaba como el estudiante presentandose.
    """
    name = profile.assistant_name
    lines = [
        f"Te llamas {name} y eres {_role(profile)}. Si el estudiante te llama {name}, "
        "te esta hablando a ti: no es su nombre.",
        f"Habla de ti en {'femenino' if profile.assistant_gender == 'FEMININE' else 'masculino'}.",
    ]
    if profile.institution_short_name:
        lines.append(f"La institucion tambien se conoce como {profile.institution_short_name}.")
    if profile.city:
        lines.append(f"Esta en {profile.city}.")
    return " ".join(lines)


def help_sentence(profile) -> str | None:
    """A donde remitir cuando no hay respuesta, con los datos de atencion que haya."""
    if not profile.help_office and not profile.website:
        return None
    parts = []
    if profile.help_office:
        place = f" ({profile.help_location})" if profile.help_location else ""
        parts.append(f"Puedes consultarlo en {profile.help_office}{place}")
        if profile.help_hours:
            parts[-1] += f", {profile.help_hours}"
    contact = [c for c in (profile.help_phone, profile.help_email) if c]
    if contact:
        parts.append(f"o comunicarte al {' / '.join(contact)}")
    if profile.website:
        parts.append(f"{'o revisar' if parts else 'Puedes revisar'} {profile.website}")
    return " ".join(parts) + "."


# Respuesta fija: con el nombre en el prompt, llama3.1:8b llego a contestar "me llamo Alexandra".
_NAME_QUESTION = re.compile(r"\b(como te llamas|cual es tu nombre|tu nombre|quien eres|como te dicen)\b")


def asks_assistant_name(question: str) -> bool:
    return bool(_NAME_QUESTION.search(_plain(question)))


def name_message(profile) -> str:
    return f"Me llamo {profile.assistant_name}, soy {_role(profile)}. ¿En qué te puedo ayudar?"


# Se anaden al prompt de sistema solo en el chat; /search son consultas sueltas.
FIRST_TURN_INSTRUCTION = (
    "Es el primer mensaje de la conversacion: empieza saludando de forma breve y cordial "
    "y despues responde."
)
FOLLOW_UP_INSTRUCTION = "La conversacion ya empezo: no vuelvas a saludar ni a presentarte."
# Para cuando el saludo se antepone fijo a la respuesta del modelo.
NO_GREETING_INSTRUCTION = "El saludo ya esta dado: no saludes ni te presentes, responde directamente."
# Con una variante, el seguimiento no prohibe saludar, solo presentarse: puede pedir
# "¡Mucho gusto, Laura!" cuando el estudiante dice su nombre. El primer turno no se le
# deja: con su regla de saludo, llama3.1:8b saludaba y no respondia la pregunta.
VARIANT_FOLLOW_UP_INSTRUCTION = "La conversacion ya empezo: no te vuelvas a presentar."

# Se anade a una variante cuando responde a la charla, que no trae contexto. Sin la
# primera frase, una variante escrita para "responde solo con el contexto" contesta a un
# "hola" que no tiene informacion. El resto conserva los limites de SMALLTALK_PROMPT.
VARIANT_SMALLTALK_NOTE = (
    "Este mensaje es un saludo, una presentacion, un agradecimiento o una pregunta sobre la "
    "propia conversacion: no lleva contexto y no lo necesita. Sigue tus instrucciones de "
    "trato y estilo. No expliques tramites ni pasos de la universidad, y no ofrezcas hacer "
    "cosas por el estudiante: solo puedes informar."
)

# Estimacion sin tokenizador: con llama3.1 el espanol midio ~4,15 caracteres por token;
# 4 deja margen a favor de no desbordar la ventana.
CHARS_PER_TOKEN = 4

Message = dict[str, str]


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


def fit_history(history: Sequence[ChatTurn], max_tokens: int, answer_chars: int) -> list[Message]:
    """Turnos previos que caben en max_tokens, del mas reciente hacia atras.

    El primer mensaje del usuario se conserva siempre: es donde suele decir quien es y
    que busca, y es lo que mas se nota si se olvida.
    """
    turns = [
        {
            "role": turn.role,
            "content": _shorten(turn.content, answer_chars) if turn.role == "assistant" else turn.content,
        }
        for turn in history
    ]
    if not turns or max_tokens <= 0:
        return []

    pinned = turns[0] if turns[0]["role"] == "user" else None
    rest = turns[1:] if pinned else turns
    budget = max_tokens - (estimate_tokens(pinned["content"]) if pinned else 0)
    if budget < 0:
        return []

    window: list[Message] = []
    for turn in reversed(rest):
        cost = estimate_tokens(turn["content"])
        if cost > budget:
            break
        window.append(turn)
        budget -= cost
    window.reverse()

    # Si se recorto, una respuesta al inicio del tramo quedaria sin la pregunta que la origino.
    while window and window[0]["role"] == "assistant" and len(window) < len(rest):
        window.pop(0)

    return ([pinned] if pinned else []) + window


def with_turn_instruction(
    system_prompt: str,
    history: Sequence[ChatTurn] | None,
    llm_greets: bool = True,
    variant: bool = False,
) -> str:
    """Anade la instruccion de saludo segun el turno. Sin historial (None) no es una conversacion.

    llm_greets=False: el saludo del primer turno lo pone el codigo, el modelo no saluda.
    variant=True: tras el primer turno, la variante decide como tratar al estudiante.
    """
    if history is None:
        return system_prompt
    if history:
        instruction = VARIANT_FOLLOW_UP_INSTRUCTION if variant else FOLLOW_UP_INSTRUCTION
    else:
        instruction = FIRST_TURN_INSTRUCTION if llm_greets else NO_GREETING_INSTRUCTION
    return f"{system_prompt}\n\n{instruction}"


def build_messages(system_prompt: str, user_content: str, history: Sequence[Message] = ()) -> list[Message]:
    """Sistema, historial y mensaje actual, en ese orden.

    Ollama reutiliza el inicio del prompt si no cambio desde la consulta anterior: con
    el contenido nuevo al final, el historial ya leido no se vuelve a procesar.
    """
    return [{"role": "system", "content": system_prompt}, *history, {"role": "user", "content": user_content}]


# Va al final, junto a la pregunta: llama3.1:8b obedece mas lo ultimo que lee. Sin el,
# 2 de 12 respuestas largas decian "segun el contexto"; con el, 0 de 18.
CONTEXT_REMINDER = "Responde directamente y como conocimiento propio, sin aludir a de donde sale la informacion."


def build_context_message(question: str, chunks: list[str]) -> str:
    """Mensaje del usuario con el contexto recuperado delante de la pregunta."""
    context = "\n\n".join(chunks)
    return f"Contexto:\n{context}\n\nPregunta: {question}\n\n{CONTEXT_REMINDER}"


def institutional_instructions(system_prompt: str | None = None) -> str:
    """Instrucciones del camino institucional: la variante elegida o, sin ella, las del repositorio."""
    return render_system_prompt(system_prompt or SYSTEM_PROMPT_TEMPLATE)


def variant_smalltalk_instructions(variant_body: str) -> str:
    """Instrucciones de la charla cuando hay una variante: la variante y sus limites."""
    return f"{render_system_prompt(variant_body)}\n\n{VARIANT_SMALLTALK_NOTE}"


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def render_system_prompt(body: str) -> str:
    """Sustituye el marcador de fallback por la frase real del sistema.

    Se usa replace y no format para que las llaves que el usuario escriba en su propia
    variante no revienten con KeyError.
    """
    return body.replace(NO_ANSWER_PLACEHOLDER, NO_ANSWER_MESSAGE)
