"""Aclaracion de las preguntas por fechas del calendario academico.

Hay fechas distintas por periodo (primer semestre, segundo semestre, intersemestral) y por
modalidad (presencial, virtual). Sin saber cual pide el estudiante, llama3.1:8b elegia una
cualquiera y la daba como respuesta. Pedirselo en el prompt no basto: el modelo no seguia
los pasos. Aqui se decide con reglas fijas y la pregunta de aclaracion es un texto fijo.

Los textos de aclaracion no llevan anos: el ano del periodo se calcula con la fecha de hoy,
asi que sirven igual cuando se suba el calendario del ano siguiente. Los periodos se nombran
como en el calendario de la USC (2027A, 2027B, periodo C 2027).
"""
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.schemas.chat import ChatTurn

INTERSEMESTER = "cursos intersemestrales (periodo C)"
FIRST = "primer semestre"
SECOND = "segundo semestre"

ASK_BOTH = (
    "¿De qué calendario necesitas la fecha: primer semestre, segundo semestre o cursos "
    "intersemestrales? Si es de un semestre, dime también si tu programa es presencial o virtual."
)
ASK_PERIOD = "¿De qué calendario necesitas la fecha: primer semestre, segundo semestre o cursos intersemestrales?"
ASK_MODALITY = "¿Tu programa es presencial o virtual?"
# La matricula de un semestre tiene cuatro tipos con fechas distintas. Con todos en el
# contexto, el modelo daba uno cualquiera o los soltaba todos: se pregunta cual, como el periodo.
ASK_ENROLLMENT = "¿Qué matrícula necesitas: ordinaria o extraordinaria, al 100% o parcial? Si quieres, te doy todas."
ASK_ENROLLMENT_KIND = "¿Necesitas la matrícula ordinaria o la extraordinaria? Si quieres, te doy las dos."
ASK_ENROLLMENT_SHARE = "¿Necesitas la matrícula al 100% o la parcial? Si quieres, te doy las dos."
_ENROLLMENT_QUESTIONS = (ASK_ENROLLMENT, ASK_ENROLLMENT_KIND, ASK_ENROLLMENT_SHARE)
_CLARIFICATIONS = (ASK_BOTH, ASK_PERIOD, ASK_MODALITY, *_ENROLLMENT_QUESTIONS)
# El calendario no trae vacaciones de fin de ano ni festivos: preguntadas, el modelo deducia
# una fecha ("despues del 20 de noviembre") o la inventaba ("del 18 de julio al 14 de junio").
NO_DATES_ANSWER = (
    "El calendario académico no tiene fechas de vacaciones de fin de año, festivos ni semana santa. "
    "Si quieres, te digo cuándo terminan las clases o las habilitaciones de un semestre."
)
# "Vacaciones de mitad de ano" tampoco son fechas del calendario: el modelo inventaba
# "del 18 al 20 de junio" con el hueco entre la matricula y las clases del periodo C.
MIDYEAR_ANSWER = (
    "El calendario académico no tiene fechas de vacaciones. A mitad de año están los cursos "
    "intersemestrales (periodo C): si quieres, te digo sus fechas, o cuándo terminan las clases "
    "del primer semestre y cuándo empiezan las del segundo."
)

# Actividades que tienen fecha en el calendario.
_ACTIVITY = re.compile(
    # Con los verbos: "¿cuando me matriculo?" y "¿cuando habilito?" son preguntas de fecha.
    r"\b(clases?|matricul\w*|parcial(es)?|supletorios?|habilit\w*|adicion\w*|"
    r"cancel\w*|induccion|inscri\w*|examen(es)? finale?s?|cambio de grupos?|"
    r"semestre|vacaciones|vacacional\w*|intersemestral(es)?|valoracion|sincronic\w*|asincronic\w*)\b"
)
# Que pide una fecha y no otra cosa ("¿como cancelo el semestre?" es un tramite).
_WHEN = re.compile(
    r"\b(cuando|fechas?|que dia|plazo|hasta que|desde que|ultimo dia|ini[cs]i\w*|empie[zs]a\w*|"
    r"empez\w*|comien[zs]a\w*|comenz\w*|termin\w*|finaliza\w*|acab\w*|cierra\w*|cerr(o|ara|aron)|"
    r"abre\w*|abri(o|ra|ran|eron)|vence\w*)\b"
)
_CALENDAR = re.compile(r"\bcalendario\b")
# Sobre el documento y no sobre una fecha: "¿que resolucion aprobo el calendario?" no
# necesita periodo, y preguntarlo dejaba al estudiante sin respuesta.
_ABOUT_CALENDAR = re.compile(
    r"\b(resolucion|aprob\w*|firm\w*|expedi\w*|acta|rige|deroga\w*|significa\w*|que es|quien\w*|vigencia)\b"
)
# Codigos de periodo ("2027B", "periodo C"): una pregunta con ellos va a los documentos,
# aunque el router la crea general ("¿que significa 2027B?" se inventaba de memoria).
_PERIOD_CODE = re.compile(r"\b(20\d\d\s?-?[abc]|periodo [abc])\b")
# No los cubre el de pregrado. Medicina solo sale si es de quinto o sexto ano (ver
# _MEDICINE_OWN_YEARS): los demas semestres de Medicina siguen el calendario general.
_OUT_OF_SCOPE = re.compile(r"\b(posgrado|postgrado|maestria|especializacion|doctorado)\b")
# Iguales en presencial y virtual: no hace falta preguntar la modalidad. La matricula
# virtual "sigue las fechas de la presencial": preguntada por virtual, el modelo repetia
# esa frase sin dar las fechas.
_SAME_FOR_BOTH = re.compile(
    r"\b(inscri\w*|admisi\w*|validaci\w*|proficiencia|matricul\w*|induccion|valoracion|"
    r"transferencia|reintegros?|traslados?)\b"
)
_ADMISSION = re.compile(r"\b(inscri\w*|admisi\w*|transferencia|reintegros?|traslados?|entrar a la universidad)\b")
# Si el estudiante pide todas, se nombran en la pregunta los tipos que deja abiertos: sin
# nombrarlos, el modelo daba uno solo (2 de 6 respuestas completas); nombrados, todos (6 de 6).
_ENROLLMENT = re.compile(r"\bmatricul\w*\b")
_HONOR = re.compile(r"\bhonor\b")
_KINDS = {"ordinaria": re.compile(r"\bordinaria\b"), "extraordinaria": re.compile(r"\bextra(ordinaria)?\b")}
_SHARES = {"al 100%": re.compile(r"(\b100\b|\bcien\b|\bcompleta\b|\btotal\b)"), "parcial": re.compile(r"\bparcial\b")}
_ALL = re.compile(r"\b(todas?|todos|ambas?|las dos|los dos|las cuatro|cualquiera|no se)\b")
ENROLLMENT_TYPES = (
    "Da las fechas de los cuatro tipos de matrícula: ordinaria al 100%, extraordinaria al 100%, "
    "ordinaria parcial y extraordinaria parcial."
)
# "Estudiantes de primer semestre" son los nuevos, no el periodo: "¿cuando es la induccion
# de estudiantes de primer semestre?" se tomaba como el periodo y no se preguntaba cual.
# Con ano detras si es el periodo: "la induccion del primer semestre de 2028".
_NEW_STUDENTS = re.compile(
    r"\b(estudiantes?|alumnos?|primiparos?|induccion)\s+(nuevos?\s+)?(de\s+|del\s+)?(primer|1er|1ro|1)\s+semestre\b"
    r"(?!\s+(de\s+|del\s+)?20\d\d)"
)

# "Vacaciones" sola no es el intersemestral: las de fin de ano no estan en el calendario.
_INTERSEMESTER = re.compile(
    r"\b(intersemestral(es)?|periodo c|cursos? (de )?vacacional\w*|cursos? de vacaciones|vacaciones de mitad de ano|"
    r"curso(s)? de verano|mitad de ano)\b"
)
# Lo que nombra los cursos y no el descanso: "cursos de vacaciones" si tiene fechas.
_COURSES = re.compile(r"\b(cursos?|intersemestral(es)?|periodo c)\b")
_MIDYEAR = re.compile(r"\bmitad de ano\b")
_NO_DATES = re.compile(r"\b(vacaciones|semana santa|festivos?|navidad)\b")
# "2027-1" y "2027-2" son como muchos estudiantes nombran los semestres.
_FIRST = re.compile(
    r"\b(primer(o)? se?me?st\w*|1(er|ro)? semestre|semestre (1|uno)|periodo a|20\d\d\s?-?a|20\d\d\s?-\s?(1|i))\b"
)
# "se?me?st\w*" acepta "smestre" y "semstre": con el error de tipeo volvia a preguntar el semestre.
_SECOND = re.compile(
    r"\b(segundo se?me?st\w*|2(do)? semestre|semestre (2|dos)|periodo b|20\d\d\s?-?b|20\d\d\s?-\s?(2|ii))\b"
)
_NEXT_SEMESTER = re.compile(r"\b(proximo|siguiente|nuevo)\s+semestre\b")
_THIS_SEMESTER = re.compile(r"\b((este|actual|presente)\s+semestre|semestre actual)\b")
_RELATIVE_WORDS = re.compile(
    r"\b(el\s+)?((pr[oó]ximo|siguiente|nuevo|este|actual|presente)\s+semestre|semestre\s+actual)\b",
    re.IGNORECASE,
)
# En una respuesta corta a la aclaracion basta con "el primero" o "segundo".
_FIRST_REPLY = re.compile(r"\b(primer(o)?|1)\b")
_SECOND_REPLY = re.compile(r"\b(segundo|2)\b")
_VIRTUAL = re.compile(r"\b(virtual(es)?|a distancia|en linea|online)\b")
_PRESENTIAL = re.compile(r"\bpresencial(es)?\b")


@dataclass
class CalendarRequest:
    """Pregunta por el calendario con lo que el estudiante ya aclaro."""

    question: str
    period: str | None
    modality: str | None
    clarification: str | None
    # True si la pregunta se armo con las respuestas a una aclaracion previa.
    from_clarification: bool = False
    year: int | None = None
    # Modalidad con la que se filtra el contexto: solo si la actividad cambia con ella.
    context_modality: str | None = None
    # Respuesta fija, sin buscar ni llamar al modelo (lo que el calendario no trae).
    fixed_answer: str | None = None

    @property
    def code(self) -> str | None:
        """El periodo como lo nombra el calendario: "2027A", "2027B" o "periodo C 2027"."""
        if self.period is None or self.year is None:
            return None
        if self.period == INTERSEMESTER:
            return f"periodo C {self.year}"
        return f"{self.year}{'A' if self.period == FIRST else 'B'}"


def resolve(
    question: str, history: Sequence[ChatTurn] | None, today: date | None = None
) -> CalendarRequest | None:
    """Que falta aclarar de una pregunta por el calendario. None si no es una de ellas.

    Completa, la pregunta se reescribe con el periodo exacto ("calendario 2027A, primer
    semestre de 2027"): el calendario trae dos "primer semestre" (2027A y, en admisiones,
    2028A) y el modelo elegia el que no era.
    """
    plain = _plain(question)
    if _OUT_OF_SCOPE.search(plain) or (_GENERAL_MEDICINE.search(plain) and _MEDICINE_OWN_YEARS.search(plain)):
        return None
    if _NO_DATES.search(plain) and _WHEN.search(plain) and not _COURSES.search(plain):
        answer = MIDYEAR_ANSWER if _MIDYEAR.search(plain) else NO_DATES_ANSWER
        return CalendarRequest(question, None, None, None, fixed_answer=answer)
    today = today or date.today()
    pending = _pending_question(history)
    if is_calendar_question(question):
        original, replies, asked = question, [], []
    elif pending and _has_slot(question):
        original, replies, asked = pending[0], [*pending[1], question], pending[2]
    else:
        return None

    relative = _relative_period(original, today)
    period = (
        _period(original)
        or (relative[0] if relative else None)
        or next((p for p in map(_reply_period, reversed(replies)) if p), None)
    )
    earlier = [turn.content for turn in history or [] if turn.role == "user"]
    modality = next((m for m in map(_modality, [original, *reversed(replies), *reversed(earlier)]) if m), None)

    if period is None and _ADMISSION.search(_plain(original)) and _explicit_year(original):
        # "Quiero entrar en 2028, ¿hasta cuando me inscribo?": el ano ya dice que admision es,
        # y la pregunta por el semestre ofrecia hasta los intersemestrales.
        return None
    needs_modality = period != INTERSEMESTER and not _SAME_FOR_BOTH.search(_plain(original))
    missing_modality = needs_modality and modality is None
    if period is None:
        clarification = ASK_BOTH if missing_modality else ASK_PERIOD
    else:
        clarification = ASK_MODALITY if missing_modality else None
    said = _plain(" ".join([original, *replies]))
    if clarification is None and period != INTERSEMESTER:
        # Ninguna pregunta del tipo se repite: si el estudiante no la contesta, lo que siga
        # abierto se da completo. Contestada a medias ("extraordinaria"), se pregunta lo que falta.
        missing = _enrollment_question(said)
        clarification = missing if missing not in asked else None

    year = None
    if clarification is None:
        relative_year = relative[1] if relative and relative[0] == period else None
        year = _explicit_year(said) or relative_year or _upcoming_year(period, today)
        question = _compose(original, period, year, modality if needs_modality else None, said)
    return CalendarRequest(
        question,
        period,
        modality,
        clarification,
        from_clarification=bool(replies),
        year=year,
        context_modality=modality if needs_modality else None,
    )


def is_calendar_question(question: str) -> bool:
    """Pregunta por una fecha del calendario ("¿cuando inician las clases?")."""
    text = _plain(question)
    if _ACTIVITY.search(text) and _WHEN.search(text):
        return True
    return bool(_CALENDAR.search(text)) and not _ABOUT_CALENDAR.search(text)


def mentions_calendar(question: str) -> bool:
    """Nombra el calendario o un periodo ("2027B"): la respuesta esta en los documentos."""
    text = _plain(question)
    return bool(_CALENDAR.search(text) or _PERIOD_CODE.search(text))


def _pending_question(history: Sequence[ChatTurn] | None) -> tuple[str, list[str], list[str]] | None:
    """Pregunta original, respuestas ya dadas y aclaraciones hechas, si el ultimo mensaje del
    asistente fue una aclaracion."""
    turns = list(history or [])
    replies: list[str] = []
    asked: list[str] = []
    i = len(turns) - 1
    while i >= 1 and turns[i].role == "assistant" and _is_clarification(turns[i].content) and turns[i - 1].role == "user":
        replies.insert(0, turns[i - 1].content)
        asked.extend(q for q in _CLARIFICATIONS if q in turns[i].content)
        # Una pregunta nueva sobre el calendario reemplaza a la que se estaba aclarando.
        if is_calendar_question(turns[i - 1].content):
            break
        i -= 2
    if not replies:
        return None
    return replies[0], replies[1:], asked


def _is_clarification(text: str) -> bool:
    return any(c in text for c in _CLARIFICATIONS)


def _has_slot(text: str) -> bool:
    plain = _plain(text)
    named = any(p.search(plain) for p in (*_KINDS.values(), *_SHARES.values(), _ALL))
    return bool(_reply_period(text) or _modality(text) or named)


def _enrollment_question(said: str) -> str | None:
    """Que falta del tipo de matricula de un semestre. None si no es matricula o ya esta dicho."""
    if not _ENROLLMENT.search(said) or _HONOR.search(said) or _ALL.search(said):
        return None
    kind = any(p.search(said) for p in _KINDS.values())
    share = any(p.search(said) for p in _SHARES.values())
    if kind and share:
        return None
    if kind:
        return ASK_ENROLLMENT_SHARE
    return ASK_ENROLLMENT_KIND if share else ASK_ENROLLMENT


def _period(text: str) -> str | None:
    plain = _NEW_STUDENTS.sub(r"\1", _plain(text))
    if _INTERSEMESTER.search(plain):
        return INTERSEMESTER
    if _FIRST.search(plain):
        return FIRST
    if _SECOND.search(plain):
        return SECOND
    return None


def _reply_period(text: str) -> str | None:
    period = _period(text)
    if period:
        return period
    plain = _NEW_STUDENTS.sub(r"\1", _plain(text))
    if _FIRST_REPLY.search(plain):
        return FIRST
    if _SECOND_REPLY.search(plain):
        return SECOND
    return None


def _modality(text: str) -> str | None:
    plain = _plain(text)
    if _VIRTUAL.search(plain):
        return "virtual"
    if _PRESENTIAL.search(plain):
        return "presencial"
    return None


def _relative_period(text: str, today: date) -> tuple[str, int] | None:
    """"El proximo semestre" o "este semestre", con la fecha de hoy. Los semestres empiezan
    en febrero y en agosto."""
    plain = _plain(text)
    if _NEXT_SEMESTER.search(plain):
        if today < date(today.year, 2, 1):
            return FIRST, today.year
        if today < date(today.year, 8, 1):
            return SECOND, today.year
        return FIRST, today.year + 1
    if _THIS_SEMESTER.search(plain):
        return (FIRST, today.year) if today.month <= 6 else (SECOND, today.year)
    return None


# Ultimo mes en que cada periodo del ano en curso sigue siendo "el" periodo: despues, el
# estudiante pregunta ya por el del ano siguiente. El segundo semestre acaba en diciembre
# con las habilitaciones; en diciembre, "segundo semestre" es el del ano que viene.
_LAST_MONTH = {FIRST: 6, INTERSEMESTER: 7, SECOND: 11}
_YEAR = re.compile(r"\b(20\d\d)")


def _upcoming_year(period: str, today: date) -> int:
    """Ano del proximo periodo pedido (o del que esta en curso)."""
    return today.year if today.month <= _LAST_MONTH[period] else today.year + 1


def _explicit_year(text: str) -> int | None:
    found = _YEAR.search(_plain(text))
    return int(found.group(1)) if found else None


def _compose(original: str, period: str, year: int, modality: str | None, said: str = "") -> str:
    """La pregunta original con el periodo exacto, con los nombres que usa el calendario.

    "segundo semestre de 2027 (2027B)" y no "calendario 2027B, ...": esa copiaba el formato de
    las lineas sueltas, que ganaban la busqueda al renglon con los cuatro tipos de matricula.
    Comparadas en 6 preguntas, es la unica que trajo el fragmento util entre los 5 primeros en todas.
    """
    if period == INTERSEMESTER:
        parts = [f"calendario periodo C {year}, cursos intersemestrales"]
    else:
        code = "A" if period == FIRST else "B"
        parts = [f"{period} de {year} ({year}{code})"]
    if modality:
        parts.append(f"pregrado {modality}")
    base = original.strip().rstrip("?¿ ").lstrip("¿")
    if period != INTERSEMESTER:
        # "El proximo semestre" se cambia por el periodo: con la frase en la pregunta, el modelo
        # elegia otro semestre aunque el parentesis dijera cual.
        base = _RELATIVE_WORDS.sub(f"el {period} de {year}", base)
    for verb, noun in _VERBS:
        base = verb.sub(noun, base)
    composed = f"¿{base}? ({', '.join(parts)})"
    said = said or _plain(original)
    if _GENERAL_MEDICINE.search(said) and not _MEDICINE_OWN_YEARS.search(said):
        composed = f"{composed} {GENERAL_MEDICINE_HINT}"
    if _ALL_EXAMS.search(said) and not _ONE_EXAM.search(said) and modality != "virtual":
        # "Tercer parcial (examen final)" esta en otra linea: el modelo daba solo dos parciales.
        return f"{composed} {ALL_EXAMS_HINT}"
    if _HONOR.search(said):
        # Las que se publican en un semestre son las del anterior: sin decirlo, el modelo
        # hablaba de "la matricula de honor del segundo semestre" para las de 2027A.
        return f"{composed} {_honor_period(period, year)}"
    types = _enrollment_types(said) if period != INTERSEMESTER else None
    return f"{composed} {types}" if types else composed


# El verbo se cambia por la actividad como la nombra el calendario: con "¿cuando habilito?"
# y la linea de habilitaciones en el contexto, el modelo respondia que no la encontraba.
_VERBS = (
    (re.compile(r"\bhabilit(o|ar|amos|an)\b", re.IGNORECASE), "hago las habilitaciones"),
    (re.compile(r"\b(me )?inscrib(o|ir|irme)\b", re.IGNORECASE), "hago la inscripción"),
)
_ALL_EXAMS = re.compile(r"\bparciales\b")
_ONE_EXAM = re.compile(r"\b((primer(o)?|segundo|tercer(o)?)\s+parcial|examen(es)? finale?s?|finales|supletorios?)\b")
ALL_EXAMS_HINT = "Da las fechas de los tres parciales: primer parcial, segundo parcial y tercer parcial (examen final)."
# Solo quinto y sexto ano de Medicina tienen calendario propio. Con "medicina" en la pregunta,
# el modelo buscaba ese calendario y no respondia "inicio de clases de primer semestre".
_GENERAL_MEDICINE = re.compile(r"\bmedicina\b")
# "Periodo A/B" sin ano es como se nombran los dos periodos del calendario de quinto y sexto.
_MEDICINE_OWN_YEARS = re.compile(r"\b(quinto|sexto|[56]\s*(°|o)?\s*ano|internado|periodo [ab])\b")
GENERAL_MEDICINE_HINT = (
    "Responde con las fechas del calendario general de pregrado: Medicina sigue ese calendario, "
    "salvo quinto y sexto año, que tienen uno propio."
)


def _honor_period(period: str, year: int) -> str:
    """Que matriculas de honor se publican en el periodo: las del semestre anterior."""
    if period == FIRST:
        own, previous = f"{year}A", f"{year - 1}B"
    else:
        own, previous = f"{year}B", f"{year}A"
    return (
        f"En el periodo {own} se publican las matrículas de honor del periodo {previous}: "
        f"llámalas matrículas de honor del periodo {previous}."
    )


def _enrollment_types(text: str) -> str | None:
    """Los tipos de matricula que pidio el estudiante, dichos al modelo con todas las letras.

    Lo que el estudiante contesta a la aclaracion ("parcial", "las dos") no esta en la pregunta
    original: sin esta frase, el modelo no lo veia y daba otro tipo, o los cuatro.
    """
    if not _ENROLLMENT.search(text) or _HONOR.search(text):
        return None
    kinds = [name for name, pattern in _KINDS.items() if pattern.search(text)] or list(_KINDS)
    shares = [name for name, pattern in _SHARES.items() if pattern.search(text)] or list(_SHARES)
    if len(kinds) == len(shares) == 2:
        return ENROLLMENT_TYPES
    types = [f"{kind} {share}" for share in shares for kind in kinds]
    if len(types) == 1:
        # Con inicio y cierre pedidos: a "¿hasta cuando...?" el modelo contestaba con la fecha
        # de apertura (0 de 3); asi, 3 de 3.
        return f"Da solo la matrícula {types[0]}, con su fecha de inicio y su fecha de cierre."
    return f"Da solo las fechas de la matrícula {types[0]} y de la {types[1]}."


# Lineas del calendario: "Calendario 2027B (segundo semestre de 2027), pregrado virtual – ...",
# "Calendario de admision 2028A ...", "Calendario periodo C 2027 ..." y los titulos "PERIODO 2027A".
_LINE_PERIOD = re.compile(r"^(calendario (de admision )?(periodo )?|periodo )(?P<code>20\d\d[ab]|c 20\d\d)\b")
_SEMESTER_CODES = re.compile(r"\b20\d\d[ab]\b")
_ONLY_PRESENTIAL = re.compile(r"pregrado presencial(?! y virtual)")
_ONLY_VIRTUAL = re.compile(r"pregrado virtual")
_OTHER_PROGRAMS = {
    "salud": re.compile(r"facultad de salud"),
    "medicina": re.compile(r"^(el programa de )?medicina"),
}


def relevant_context(chunk: str, request: CalendarRequest, question: str) -> str:
    """El fragmento sin las lineas de otro periodo, otra modalidad u otro programa.

    Con todo el calendario a la vista, el modelo tomaba la linea vecina: a los parciales
    virtuales les dio las fechas de los supletorios presenciales, y a las adiciones en
    virtual, la regla de la Facultad de Salud. Las lineas sin periodo ni modalidad se quedan.
    """
    code = request.code
    if code is None:
        return chunk
    code = _plain(code)
    asked = _plain(question)
    kept = []
    for line in chunk.splitlines():
        plain = _plain(line.strip())
        if plain and not _belongs(plain, code, request.context_modality, asked):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _belongs(line: str, code: str, modality: str | None, asked: str) -> bool:
    for name, pattern in _OTHER_PROGRAMS.items():
        if pattern.search(line) and name not in asked:
            return False
    if _OTHER_PROGRAMS["medicina"].search(line) and not _MEDICINE_OWN_YEARS.search(asked):
        # El calendario propio de Medicina es solo de quinto y sexto ano.
        return False
    own = _LINE_PERIOD.match(line)
    if own:
        own_code = own.group("code")
        if (f"periodo {own_code}" if own_code.startswith("c ") else own_code) != code:
            return False
    else:
        codes = set(_SEMESTER_CODES.findall(line))
        if code.startswith("periodo c"):
            if codes and "periodo c" not in line:
                return False
        elif codes and code not in codes:
            return False
    if modality == "virtual" and _ONLY_PRESENTIAL.search(line):
        return False
    if modality == "presencial" and _ONLY_VIRTUAL.search(line):
        return False
    return True


# Actividades que el calendario deja sin fecha ("no tienen fecha en el calendario academico;
# las define cada Direccion de programa"). El modelo tomaba esa frase como "no hay respuesta",
# o ponia la fecha de otra linea: se responde con la linea del documento, sin modelo.
_UNDATED_TOPICS = (
    (re.compile(r"\b(parcial(es)?|examen(es)? finale?s?|finales)\b"), re.compile(r"parcial")),
    (re.compile(r"\b(sincronic\w*|asincronic\w*|cierre de actividades)\b"), re.compile(r"sincronic")),
)
_DATED_ANYWAY = re.compile(r"\b(supletorios?|habilitaci\w*|matricul\w*)\b")
_UNDATED = re.compile(r"no tienen? fecha|las? defin\w* cada")


# Actividades con nombre propio en el calendario. Si la pregunta nombra una y ninguna linea
# del periodo y la modalidad la menciona, el calendario no la trae: a "adiciones en virtual"
# el modelo contesto con la fecha de la matricula.
_NAMED_ACTIVITIES = (
    "adicion", "cancel", "parcial", "supletori", "habilit", "matricul", "induccion",
    "inscri", "cambio de grupo", "valoracion", "sincronic", "honor",
)


def covers_activity(chunks: Sequence[str], question: str) -> bool:
    """Si el contexto menciona cada actividad con nombre que trae la pregunta."""
    asked = _plain(question)
    context = _plain("\n".join(chunks))
    return all(stem in context for stem in _NAMED_ACTIVITIES if stem in asked)


def undated_answer(request: CalendarRequest, chunks: Sequence[str], question: str) -> str | None:
    """La linea del calendario que dice que la actividad pedida no tiene fecha, si la hay."""
    asked = _plain(question)
    if request.code is None or _DATED_ANYWAY.search(asked):
        return None
    labels = [label for topic, label in _UNDATED_TOPICS if topic.search(asked)]
    if not labels:
        return None
    for chunk in chunks:
        for line in chunk.splitlines():
            head, dash, rest = line.strip().partition(" – ")
            activity, colon, text = rest.partition(":")
            if not (dash and colon and _UNDATED.search(_plain(text))):
                continue
            if any(label.search(_plain(activity)) for label in labels):
                where = _period_words(request)
                return f"{where}, {activity[:1].lower()}{activity[1:]}: {text.strip()}"
    return None


# Resumenes con periodo propio: "2027A presencial: 1 de febrero", "para 2028A: del 2 de ...".
_SUMMARY_PERIOD = re.compile(r"\b(20\d\d)[ab]\b[^:.;]{0,30}:")
_ANY_YEAR = re.compile(r"20\d\d")


def missing_period_answer(request: CalendarRequest, chunks: Sequence[str], question: str) -> str | None:
    """Texto fijo si el calendario no trae el ano del periodo pedido ("segundo semestre de 2026").

    Se mira en los fragmentos sin filtrar. Con solo lineas de otros anos, el modelo movia una
    fecha de ano: al segundo semestre de 2026 le dio "30 de noviembre de 2026".
    """
    if request.code is None or request.year is None or _HONOR.search(_plain(question)):
        return None
    years: set[int] = set()
    for chunk in chunks:
        for line in chunk.splitlines():
            plain = _plain(line.strip())
            if _HONOR.search(plain):
                # "matriculas de honor del periodo 2026B" no son fechas de 2026B.
                continue
            own = _LINE_PERIOD.match(plain)
            if own:
                years.add(int(_ANY_YEAR.search(own.group("code")).group()))
            years.update(int(found.group(1)) for found in _SUMMARY_PERIOD.finditer(plain))
    if not years or request.year in years:
        return None
    if request.period == INTERSEMESTER:
        label = f"de los cursos intersemestrales de {request.year} (periodo C)"
    else:
        label = f"del {request.period} de {request.year} ({request.code})"
    return f"El calendario académico que tengo no trae fechas {label}. Puedes revisar www.usc.edu.co."


def _period_words(request: CalendarRequest) -> str:
    if request.period == INTERSEMESTER:
        where = f"En los cursos intersemestrales (periodo C {request.year})"
    else:
        where = f"En el {request.period} de {request.year} ({request.code})"
    return f"{where}, pregrado {request.context_modality}" if request.context_modality else where


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))
