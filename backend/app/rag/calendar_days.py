"""Preguntas por un dia o un mes concreto, respondidas con las fechas del calendario.

"¿El 20 de julio hay clase?" obliga a ver todo el calendario y comparar rangos de fechas. El
modelo no lo hacia bien: contesto "no" con una razon inventada ("es el ultimo dia de la
matricula ordinaria", que termina el 21), y a "¿que pasa el 2 de agosto?" solo nombro las
clases virtuales. Aqui se leen las lineas del calendario y se compara cada rango con el dia.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTH = "(" + "|".join(MONTHS) + "|setiembre)"

NO_HOLIDAYS = "El calendario académico no trae los festivos: si ese día es festivo, no hay clases."

# Lineas propias del calendario de pregrado: "Calendario 2027A (primer semestre de 2027),
# pregrado presencial – Inicio de clases: 1 de febrero de 2027." Los resumenes "todos los
# periodos" repiten las mismas fechas y Medicina tiene su propio calendario: no se leen.
_LINE = re.compile(
    r"^calendario (?P<admission>de admision )?(periodo )?(?P<code>20\d\d[ab]|c 20\d\d) "
    r"\((?P<name>[^)]*)\), (?P<scope>pregrado[^–]*?) – (?P<activity>[^:]+): (?P<text>.+?)\.?$"
)
_RANGE = re.compile(
    rf"del (?P<d1>\d{{1,2}})(?: de (?P<m1>{_MONTH}))?(?: de (?P<y1>20\d\d))? (?:al|hasta el) "
    rf"(?P<d2>\d{{1,2}}) de (?P<m2>{_MONTH}) de (?P<y2>20\d\d)"
)
_UNTIL = re.compile(rf"hasta el (?P<d>\d{{1,2}}) de (?P<m>{_MONTH}) de (?P<y>20\d\d)")
_DAYS = re.compile(rf"(?P<d1>\d{{1,2}})(?: y (?P<d2>\d{{1,2}}))? de (?P<m>{_MONTH}) de (?P<y>20\d\d)")

# Que pregunta por un dia: "¿el 20 de julio hay clase?", "¿que pasa el 2 de agosto?".
_DAY = re.compile(rf"\b(?P<d>\d{{1,2}}) de (?P<m>{_MONTH})(?: (?:de|del) (?P<y>20\d\d))?\b")
_DAY_INTENT = re.compile(
    r"\b(hay|habra|tengo|tenemos|toca|pasa|sucede|ocurre|se estudia|estudiamos|festivo|es dia|clases?|abre|abren)\b"
)
_ABOUT_CLASSES = re.compile(r"\bclases?\b")
# Que pregunta por un mes: "¿que fechas importantes hay en febrero?".
_MONTH_ONLY = re.compile(rf"\b(?:en|de|para|durante) (?P<m>{_MONTH})(?: (?:de|del) (?P<y>20\d\d))?\b")
_MONTH_INTENT = re.compile(r"\b(que hay|que pasa|fechas importantes|que fechas|actividades|eventos|que tengo|que toca)\b")
# Con una actividad con nombre, la pregunta es por esa actividad: la resuelve el calendario.
_NAMED_ACTIVITY = re.compile(
    r"\b(matricul\w*|parcial\w*|supletori\w*|habilit\w*|adicion\w*|cancel\w*|inscri\w*|"
    r"induccion|valoracion|honor|cambio de grupo)\b"
)


@dataclass(frozen=True)
class Event:
    code: str  # "2027a", "c 2027"
    name: str  # "primer semestre de 2027", "cursos intersemestrales"
    admission: bool
    modality: str  # "presencial", "virtual", "presencial y virtual" o ""
    activity: str
    text: str
    start: date | None  # None en "hasta el 10 de febrero"
    end: date

    @property
    def period(self) -> str:
        if self.code.startswith("c "):
            return f"cursos intersemestrales (periodo C {self.code[2:]})"
        label = f"{self.name} ({self.code.upper()})"
        return f"admisiones del {label}" if self.admission else label


def asks_about_day(question: str) -> bool:
    """Pregunta por lo que hay un dia o un mes, no por la fecha de una actividad."""
    text = _plain(question)
    if _DAY.search(text):
        return bool(_DAY_INTENT.search(text))
    return bool(_MONTH_ONLY.search(text) and _MONTH_INTENT.search(text) and not _NAMED_ACTIVITY.search(text))


def answer(question: str, contents: Iterable[str], today: date) -> str | None:
    """La respuesta con las fechas del calendario. None si no hay calendario o la fecha no existe."""
    events = parse(contents)
    if not events:
        return None
    text = _plain(question)
    day = _DAY.search(text)
    if day:
        asked = _date(day.group("d"), day.group("m"), day.group("y"), today)
        if asked is None:
            return None
        if _ABOUT_CLASSES.search(text):
            # A quien pregunta si hay clase no le sirven las inscripciones de los aspirantes.
            events = [event for event in events if not event.admission]
        return _day_answer(asked, events)
    month = _MONTH_ONLY.search(text)
    if month:
        return _month_answer(_month_number(month.group("m")), month.group("y"), events, today)
    return None


def parse(contents: Iterable[str]) -> list[Event]:
    """Las lineas del calendario con fecha, sin repetidas (estan en varios fragmentos)."""
    seen: dict[tuple, Event] = {}
    shared: set[tuple[str, str]] = set()
    for content in contents:
        for raw in content.splitlines():
            line = raw.strip()
            found = _LINE.match(_plain(line))
            if found and _SAME_DATES.search(found.group("text")):
                shared.add((found.group("code"), _plain(found.group("activity")).strip()))
            event = _event(line)
            if event:
                seen.setdefault((event.code, event.admission, event.modality, event.activity, event.text), event)
    return [_with_shared_dates(event, shared) for event in seen.values()]


# "Matricula academica (virtual): sujeta a las mismas fechas ... de los programas presenciales".
_SAME_DATES = re.compile(r"mismas fechas")


def _with_shared_dates(event: Event, shared: set[tuple[str, str]]) -> Event:
    """La linea presencial vale tambien para virtual si la virtual dice "las mismas fechas"."""
    activity = _plain(event.activity)
    if event.modality == "presencial" and any(code == event.code and activity.startswith(a) for code, a in shared):
        return replace(event, modality="presencial y virtual")
    return event


def _event(line: str) -> Event | None:
    found = _LINE.match(_plain(line))
    if not found:
        return None
    # El texto se toma de la linea original, con sus tildes: _plain no cambia posiciones.
    original = line[found.start("activity"):found.end("text")]
    activity, _, text = original.partition(": ")
    dates = _dates(found.group("text"))
    if dates is None:
        return None
    scope = found.group("scope").strip()
    modality = scope.removeprefix("pregrado").strip()
    return Event(
        code=found.group("code"),
        name=line[found.start("name"):found.end("name")],
        admission=bool(found.group("admission")),
        modality=modality,
        activity=activity.strip(),
        text=text.strip().rstrip("."),
        start=dates[0],
        end=dates[1],
    )


def _dates(text: str) -> tuple[date | None, date] | None:
    found = _RANGE.search(text)
    if found:
        end = _make(found.group("d2"), found.group("m2"), found.group("y2"))
        start = _make(found.group("d1"), found.group("m1") or found.group("m2"), found.group("y1") or found.group("y2"))
        if start and end and start > end and not found.group("y1"):
            # "del 20 de diciembre hasta el 20 de enero de 2027": el inicio es del ano anterior.
            start = start.replace(year=start.year - 1)
        return (start, end) if end else None
    found = _UNTIL.search(text)
    if found:
        end = _make(found.group("d"), found.group("m"), found.group("y"))
        return (None, end) if end else None
    found = _DAYS.search(text)
    if found:
        start = _make(found.group("d1"), found.group("m"), found.group("y"))
        end = _make(found.group("d2") or found.group("d1"), found.group("m"), found.group("y"))
        return (start, end) if start and end else None
    return None


def _class_windows(events: list[Event]) -> dict[str, tuple[Event, date, date]]:
    """Periodo de clases de cada periodo: del inicio de clases a la finalizacion."""
    starts: dict[str, list[Event]] = {}
    ends: dict[str, list[Event]] = {}
    for event in events:
        if event.admission:
            continue
        activity = _plain(event.activity)
        if activity.startswith("inicio de clases"):
            starts.setdefault(event.code, []).append(event)
        elif activity.startswith("finalizacion"):
            ends.setdefault(event.code, []).append(event)
    windows = {}
    for code, opening in starts.items():
        if code in ends:
            windows[code] = (opening[0], min(e.end for e in opening), max(e.end for e in ends[code]))
    return windows


def _day_answer(day: date, events: list[Event]) -> str:
    windows = _class_windows(events)
    parts = [_classes_sentence(day, windows, events)]
    happening = _on_day(day, events, windows)
    if happening:
        parts.append("Ese día, en el calendario académico:\n" + "\n".join(happening))
    parts.append(NO_HOLIDAYS)
    return "\n\n".join(parts)


def _classes_sentence(day: date, windows: dict[str, tuple[Event, date, date]], events: list[Event]) -> str:
    when = f"El {WEEKDAYS[day.weekday()]} {_long(day)}"
    inside = [(code, w) for code, w in windows.items() if w[1] <= day <= w[2]]
    if inside:
        described = " y ".join(
            f"{_of(w[0])}{_comma(_modalities(events, code))} (clases del {_short(w[1], w[2])} al {_long(w[2])})"
            for code, w in inside
        )
        sentence = f"{when} está dentro del periodo de clases {described}."
        if day.weekday() == 6:
            sentence += " Es domingo: los días de clase dependen de tu horario."
        return sentence
    before = max((w for w in windows.values() if w[2] < day), key=lambda w: w[2], default=None)
    after = min((w for w in windows.values() if w[1] > day), key=lambda w: w[1], default=None)
    if before is None and after is None:
        return f"{when} no está en el calendario académico que tengo."
    sentence = f"{when} no hay clases de pregrado"
    around = []
    if before:
        around.append(f"las clases {_of(before[0])} terminan el {_long(before[2])}")
    if after:
        around.append(f"las {_of(after[0])} empiezan el {_long(after[1])}")
    else:
        around.append("el calendario no trae el inicio de clases siguiente")
    return f"{sentence}: {' y '.join(around)}."


def _of(event: Event) -> str:
    """"del primer semestre de 2027 (2027A)" o "de los cursos intersemestrales (periodo C 2027)"."""
    return f"de los {event.period}" if event.code.startswith("c ") else f"del {event.period}"


def _comma(text: str) -> str:
    return f", {text}" if text else ""


def _modalities(events: list[Event], code: str) -> str:
    found = {e.modality for e in events if e.code == code and not e.admission and e.modality}
    if {"presencial", "virtual"} <= found:
        return "presencial y virtual"
    return " y ".join(sorted(found))


def _on_day(day: date, events: list[Event], windows: dict[str, tuple[Event, date, date]]) -> list[str]:
    lines: dict[tuple[str, str, str], tuple[tuple, set[str]]] = {}
    for event in events:
        start = event.start
        if start is None:
            # "Hasta el 10 de febrero": abierto desde que empiezan las clases de ese periodo.
            window = windows.get(event.code)
            start = window[1] if window else event.end
        if start <= day <= event.end:
            # Primero lo que empieza o termina ese dia; despues, lo que cierra antes.
            order = (day not in (start, event.end), event.end)
            lines.setdefault((event.period, event.activity, event.text), (order, set()))[1].add(event.modality)
    ordered = sorted(lines.items(), key=lambda item: item[1][0])
    return [f"- {activity}, {period}{_joined(mods)}: {text}." for (period, activity, text), (_, mods) in ordered]


def _month_answer(month: int, year: str | None, events: list[Event], today: date) -> str | None:
    year_number = int(year) if year else (today.year if month >= today.month else today.year + 1)
    first = date(year_number, month, 1)
    last = date(year_number + month // 12, month % 12 + 1, 1)
    found: dict[tuple[str, str, str], tuple[date, set[str]]] = {}
    for event in events:
        start = event.start or event.end
        if start < last and event.end >= first:
            key = (event.period, event.activity, event.text)
            entry = found.setdefault(key, (max(start, first), set()))
            entry[1].add(event.modality)
    title = f"{MONTHS[month - 1]} de {year_number}"
    if not found:
        return f"El calendario académico no trae actividades en {title}. {NO_HOLIDAYS}"
    ordered = sorted(found.items(), key=lambda item: item[1][0])
    lines = [f"- {activity}, {period}{_joined(mods)}: {text}." for (period, activity, text), (_, mods) in ordered]
    return f"En {title}, el calendario académico trae:\n" + "\n".join(lines) + f"\n\n{NO_HOLIDAYS}"


def _joined(modalities: set[str]) -> str:
    names = set()
    for modality in modalities:
        names.update(m for m in modality.split(" y ") if m)
    if not names:
        return ""
    return ", " + (" y ".join(sorted(names)))


def _date(day: str, month: str, year: str | None, today: date) -> date | None:
    """El dia pedido; sin ano, el proximo que llega (en diciembre, "20 de julio" es del ano que viene)."""
    asked = _make(day, month, year or str(today.year))
    if asked is None or year:
        return asked
    return asked if asked >= today else _make(day, month, str(today.year + 1))


def _make(day: str, month: str, year: str) -> date | None:
    try:
        return date(int(year), _month_number(month), int(day))
    except ValueError:
        return None


def _month_number(name: str) -> int:
    return 9 if name == "setiembre" else MONTHS.index(name) + 1


def _long(day: date) -> str:
    return f"{day.day} de {MONTHS[day.month - 1]} de {day.year}"


def _short(start: date, end: date) -> str:
    return f"{start.day} de {MONTHS[start.month - 1]}" if start.year == end.year else _long(start)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))
