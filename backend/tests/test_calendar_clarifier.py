from datetime import date

import pytest

from app.rag import calendar_clarifier as cc
from app.schemas.chat import ChatTurn


# Diciembre de 2026: el proximo primer semestre es 2027A y el proximo segundo, 2027B.
HOY = date(2026, 12, 20)


def _resolver(pregunta, historial):
    return cc.resolve(pregunta, historial, today=HOY)


def _historial(*pares):
    return [ChatTurn(role=rol, content=texto) for rol, texto in pares]


@pytest.mark.parametrize(
    "pregunta",
    ["cuando inician las clases ?", "hasta cuándo hay supletorios", "¿Me envías el calendario académico?"],
)
def test_sin_periodo_ni_modalidad_pide_las_dos_cosas(pregunta):
    resultado = _resolver(pregunta, [])

    assert resultado.clarification == cc.ASK_BOTH


def test_con_periodo_y_sin_modalidad_pide_solo_la_modalidad():
    assert _resolver("¿cuándo inician las clases del segundo semestre?", []).clarification == cc.ASK_MODALITY


def test_con_modalidad_y_sin_periodo_pide_solo_el_periodo():
    assert _resolver("¿cuándo inician las clases virtuales?", []).clarification == cc.ASK_PERIOD


def test_el_intersemestral_no_necesita_modalidad():
    resultado = _resolver("¿cuándo empiezan los cursos intersemestrales?", [])

    assert resultado.clarification is None
    assert resultado.period == cc.INTERSEMESTER


def test_una_pregunta_completa_no_se_aclara_y_lleva_el_periodo_que_dijo():
    resultado = _resolver("¿cuándo inician las clases presenciales del 2028A?", [])

    assert resultado.clarification is None
    assert resultado.question.endswith("(primer semestre de 2028 (2028A), pregrado presencial)")


@pytest.mark.parametrize(
    "hoy, periodo",
    [
        (date(2026, 12, 20), "primer semestre de 2027 (2027A)"),
        (date(2027, 3, 10), "primer semestre de 2027 (2027A)"),
        (date(2027, 8, 15), "primer semestre de 2028 (2028A)"),
    ],
)
def test_el_primer_semestre_es_el_proximo_o_el_que_esta_en_curso(hoy, periodo):
    resultado = cc.resolve("¿cuándo inician las clases presenciales del primer semestre?", [], today=hoy)

    assert periodo in resultado.question


def test_el_intersemestral_se_nombra_como_en_el_calendario():
    resultado = _resolver("¿cuándo empiezan los cursos intersemestrales?", [])

    assert resultado.question.endswith("(calendario periodo C 2027, cursos intersemestrales)")


@pytest.mark.parametrize(
    "pregunta",
    [
        "¿Qué es la matrícula académica?",
        "¿cómo cancelo el semestre?",
        "¿cuándo son las clases de medicina de quinto año?",
        "cuando inicia el periodo B de medicina",
        "hola",
    ],
)
def test_lo_que_no_pide_una_fecha_del_calendario_de_pregrado_no_se_toca(pregunta):
    assert _resolver(pregunta, []) is None


def test_la_respuesta_a_la_aclaracion_completa_la_pregunta_original():
    historial = _historial(("user", "cuando inician las clases ?"), ("assistant", cc.ASK_BOTH))

    resultado = _resolver("presencial, el primero", historial)

    assert resultado.clarification is None
    assert resultado.from_clarification
    assert resultado.question == "¿cuando inician las clases? (primer semestre de 2027 (2027A), pregrado presencial)"


def test_si_la_respuesta_deja_algo_sin_aclarar_se_pregunta_solo_eso():
    historial = _historial(("user", "cuando terminan las clases"), ("assistant", f"¡Hola! Soy Sara. {cc.ASK_BOTH}"))

    resultado = _resolver("segundo semestre", historial)

    assert resultado.clarification == cc.ASK_MODALITY


def test_la_segunda_aclaracion_conserva_la_pregunta_original_y_lo_ya_dicho():
    historial = _historial(
        ("user", "cuando terminan las clases"),
        ("assistant", cc.ASK_BOTH),
        ("user", "segundo semestre"),
        ("assistant", cc.ASK_MODALITY),
    )

    resultado = _resolver("virtual", historial)

    assert resultado.clarification is None
    assert resultado.question == "¿cuando terminan las clases? (segundo semestre de 2027 (2027B), pregrado virtual)"


def test_la_modalidad_dicha_antes_en_la_conversacion_no_se_vuelve_a_preguntar():
    historial = _historial(("user", "estudio un programa virtual"), ("assistant", "¡Qué bien!"))

    assert _resolver("¿cuándo inician las clases?", historial).clarification == cc.ASK_PERIOD


def test_otra_pregunta_tras_la_aclaracion_no_se_mezcla_con_la_anterior():
    historial = _historial(("user", "cuando inician las clases"), ("assistant", cc.ASK_BOTH))

    assert _resolver("¿dónde queda la secretaría académica?", historial) is None


@pytest.mark.parametrize("pregunta", ["¿Cuándo es la matrícula?", "¿cuándo son las inscripciones?"])
def test_lo_que_es_igual_en_presencial_y_virtual_solo_pide_el_periodo(pregunta):
    assert _resolver(pregunta, []).clarification == cc.ASK_PERIOD


@pytest.mark.parametrize(
    "pregunta",
    [
        "cuando es la induccion de estudiantes de primer semestre",
        "¿cuándo es la inducción de primer semestre?",
        "cuando es la induccion para los alumnos nuevos de 1er semestre",
    ],
)
def test_estudiantes_de_primer_semestre_no_es_el_periodo(pregunta):
    # Con "virtual" dicho antes, como en la conversacion donde fallo.
    historial = _historial(("user", "cuando es el examen final en virtual"), ("assistant", "Del 18 al 22 de mayo."))

    assert _resolver(pregunta, historial).clarification == cc.ASK_PERIOD


def test_la_induccion_con_el_periodo_dicho_no_se_aclara():
    resultado = _resolver("cuando es la induccion de estudiantes de primer semestre del segundo semestre", [])

    assert resultado.clarification is None
    assert resultado.period == cc.SECOND


def test_la_respuesta_a_la_aclaracion_de_la_induccion_completa_la_pregunta():
    historial = _historial(("user", "cuando es la induccion de estudiantes de primer semestre"), ("assistant", cc.ASK_PERIOD))

    resultado = _resolver("segundo semestre", historial)

    assert resultado.clarification is None
    assert resultado.question == "¿cuando es la induccion de estudiantes de primer semestre? (segundo semestre de 2027 (2027B))"


def test_una_pregunta_nueva_durante_la_aclaracion_reemplaza_a_la_anterior():
    historial = _historial(
        ("user", "cuando es el tercer parcial en virtual?"),
        ("assistant", cc.ASK_PERIOD),
        ("user", "cuando es la induccion de estudiantes de primer semestre"),
        ("assistant", cc.ASK_PERIOD),
    )

    resultado = _resolver("primer semestre", historial)

    assert resultado.question == "¿cuando es la induccion de estudiantes de primer semestre? (primer semestre de 2027 (2027A))"


@pytest.mark.parametrize(
    "pregunta, aclaracion",
    [
        ("¿cuándo es la matrícula del primer semestre?", cc.ASK_ENROLLMENT),
        ("¿cuándo abre la matrícula extraordinaria del primer semestre?", cc.ASK_ENROLLMENT_SHARE),
        ("¿hasta cuándo va la matrícula parcial del segundo semestre?", cc.ASK_ENROLLMENT_KIND),
    ],
)
def test_la_matricula_de_un_semestre_pregunta_el_tipo_que_falta(pregunta, aclaracion):
    assert _resolver(pregunta, []).clarification == aclaracion


def test_la_matricula_pregunta_primero_el_semestre_y_despues_el_tipo():
    historial = _historial(("user", "cuando abre la matricula extraordinaria"), ("assistant", cc.ASK_PERIOD))

    assert _resolver("primer semestre", historial).clarification == cc.ASK_ENROLLMENT_SHARE


def test_la_respuesta_al_tipo_completa_la_pregunta():
    historial = _historial(
        ("user", "cuando abre la matricula extraordinaria"),
        ("assistant", cc.ASK_PERIOD),
        ("user", "primer semestre"),
        ("assistant", cc.ASK_ENROLLMENT_SHARE),
    )

    resultado = _resolver("la parcial", historial)

    assert resultado.clarification is None
    assert resultado.question == (
        "¿cuando abre la matricula extraordinaria? (primer semestre de 2027 (2027A)) "
        "Da solo la matrícula extraordinaria parcial, con su fecha de inicio y su fecha de cierre."
    )


@pytest.mark.parametrize(
    "respuesta, tipos",
    [
        ("todas", cc.ENROLLMENT_TYPES),
        ("no sé", cc.ENROLLMENT_TYPES),
    ],
)
def test_lo_que_sigue_abierto_tras_preguntar_el_tipo_se_da_completo(respuesta, tipos):
    historial = _historial(("user", "cuándo es la matrícula del segundo semestre?"), ("assistant", cc.ASK_ENROLLMENT))

    resultado = _resolver(respuesta, historial)

    assert resultado.clarification is None
    assert resultado.question.endswith(tipos)


def test_el_tipo_elegido_va_en_la_pregunta_aunque_lo_diga_en_las_respuestas():
    historial = _historial(
        ("user", "hasta cuando me puedo matricular en el segundo semestre"),
        ("assistant", cc.ASK_ENROLLMENT),
        ("user", "extraordinaria"),
        ("assistant", cc.ASK_ENROLLMENT_SHARE),
    )

    pregunta = _resolver("parcial", historial).question

    assert pregunta.endswith("Da solo la matrícula extraordinaria parcial, con su fecha de inicio y su fecha de cierre.")


def test_un_tipo_completo_en_la_pregunta_no_se_aclara():
    resultado = _resolver("¿cuándo es la matrícula ordinaria al 100% del segundo semestre?", [])

    assert resultado.clarification is None
    assert resultado.question.endswith("Da solo la matrícula ordinaria al 100%, con su fecha de inicio y su fecha de cierre.")


@pytest.mark.parametrize(
    "pregunta",
    [
        "¿cuándo es la matrícula de los cursos intersemestrales?",
    ],
)
def test_sin_tipos_si_no_aplican(pregunta):
    resultado = _resolver(pregunta, [])

    assert resultado.clarification is None
    assert resultado.question.endswith(")")


def test_contestado_a_medias_pregunta_lo_que_falta_una_sola_vez():
    historial = _historial(("user", "cuándo es la matrícula del segundo semestre?"), ("assistant", cc.ASK_ENROLLMENT))

    assert _resolver("extraordinaria", historial).clarification == cc.ASK_ENROLLMENT_SHARE

    historial += _historial(("user", "extraordinaria"), ("assistant", cc.ASK_ENROLLMENT_SHARE))
    resultado = _resolver("las dos", historial)

    assert resultado.clarification is None
    assert resultado.question.endswith(
        "Da solo las fechas de la matrícula extraordinaria al 100% y de la extraordinaria parcial."
    )


# --- Errores de la bateria sobre todo el calendario ---


def test_la_resolucion_del_calendario_no_pide_periodo():
    assert _resolver("qué resolución aprobó el calendario académico 2027", []) is None


def test_un_codigo_de_periodo_va_a_los_documentos():
    assert cc.mentions_calendar("qué significa 2027B")
    assert cc.mentions_calendar("qué es el periodo C")
    assert not cc.mentions_calendar("qué es una habilitación")


def test_la_induccion_del_primer_semestre_con_ano_es_el_periodo():
    resultado = _resolver("cuando es la induccion del primer semestre de 2028", [])

    assert resultado.clarification is None
    assert resultado.code == "2028A"


def test_la_valoracion_academica_no_pide_modalidad():
    resultado = _resolver("hasta cuando presento la prueba de valoración académica del primer semestre de 2028", [])

    assert resultado.clarification is None
    assert resultado.code == "2028A"


@pytest.mark.parametrize("pregunta, codigo", [
    ("cuando es el primer parcial del 2027-2 presencial", "2027B"),
    ("cuando inician las clases del 2027-1 virtual", "2027A"),
])
def test_los_semestres_con_guion(pregunta, codigo):
    assert _resolver(pregunta, []).code == codigo


@pytest.mark.parametrize("hoy, codigo", [
    (date(2026, 12, 20), "2027A"),
    (date(2027, 1, 15), "2027A"),
    (date(2027, 3, 10), "2027B"),
    (date(2027, 9, 1), "2028A"),
])
def test_el_proximo_semestre_sale_de_la_fecha(hoy, codigo):
    resultado = cc.resolve("cuándo inician las clases el próximo semestre presencial", [], today=hoy)

    assert resultado.clarification is None
    assert resultado.code == codigo


@pytest.mark.parametrize("pregunta", [
    "cuando salgo a vacaciones de fin de año",
    "cuando es semana santa",
    "cuando son los festivos de noviembre",
])
def test_lo_que_el_calendario_no_trae_tiene_respuesta_fija(pregunta):
    assert _resolver(pregunta, []).fixed_answer == cc.NO_DATES_ANSWER


def test_los_cursos_de_vacaciones_son_el_intersemestral():
    resultado = _resolver("cuando terminan los cursos de vacaciones", [])

    assert resultado.fixed_answer is None
    assert resultado.period == cc.INTERSEMESTER


def test_la_matricula_de_honor_pide_decir_de_que_periodo_es():
    pregunta = _resolver("hasta cuando reclamo la matricula de honor en el segundo semestre", []).question

    assert pregunta.endswith(
        "En el periodo 2027B se publican las matrículas de honor del periodo 2027A: "
        "llámalas matrículas de honor del periodo 2027A."
    )


CONTEXTO = "\n".join([
    "PERIODO 2027A (PRIMER SEMESTRE DE 2027) – PREGRADO PRESENCIAL",
    "Calendario 2027A (primer semestre de 2027), pregrado presencial – Adiciones: hasta el 10 de febrero de 2027.",
    "Calendario 2027A (primer semestre de 2027), Facultad de Salud – Las adiciones para los cursos prácticos están sujetas a rotaciones.",
    "Calendario 2027A (primer semestre de 2027), pregrado virtual – Parciales (primer parcial, segundo parcial y tercer parcial o examen final): no tienen fecha en el calendario académico; las define cada Dirección de programa con su cronograma interno.",
    "Calendario 2027B (segundo semestre de 2027), pregrado virtual – Inicio de clases: 2 de agosto de 2027.",
    "Calendario de admisión 2028A (primer semestre de 2028), pregrado presencial y virtual – Inducción de estudiantes de primer semestre: 27 y 28 de enero de 2028.",
    "Calendario periodo C 2027 (cursos intersemestrales), pregrado – Inicio de clases: 21 de junio de 2027.",
    "Exámenes supletorios de pregrado presencial, todos los periodos: 2027A primer parcial: del 2 al 15 de marzo de 2027. 2027B primer parcial: del 31 de agosto al 14 de septiembre de 2027.",
    "Inicio de clases de pregrado en 2027, todos los periodos: 2027A presencial: 1 de febrero de 2027. Periodo C intersemestral: 21 de junio de 2027. 2027B presencial: 2 de agosto de 2027.",
    "Matrícula académica del segundo semestre de 2027 (2027B), pregrado presencial y virtual: ordinaria al 100% del 20 de junio.",
    "Significado de los periodos: 2027A es el primer semestre de 2027.",
])


def _lineas(pregunta):
    pedido = _resolver(pregunta, [])
    return [linea for linea in cc.relevant_context(CONTEXTO, pedido, pregunta).splitlines() if linea]


def test_el_contexto_virtual_quita_lo_presencial_lo_de_otro_periodo_y_salud():
    lineas = _lineas("hasta cuando hay adiciones en virtual del primer semestre")

    assert not any("pregrado presencial –" in l or "Salud" in l for l in lineas)
    assert not any(l.startswith(("Calendario 2027B", "Calendario de admisión 2028A", "Matrícula")) for l in lineas)
    assert any("Parciales" in l for l in lineas)
    assert any("Significado" in l for l in lineas)


def test_el_contexto_de_salud_se_queda_si_lo_pregunta():
    lineas = _lineas("hasta cuando son las adiciones de la facultad de salud del primer semestre presencial")

    assert any("Salud" in l for l in lineas)


def test_el_contexto_intersemestral_deja_sus_lineas_y_los_resumenes_que_lo_nombran():
    lineas = _lineas("cuando empiezan los intersemestrales")

    assert any(l.startswith("Calendario periodo C") for l in lineas)
    assert any(l.startswith("Inicio de clases de pregrado") for l in lineas)
    assert not any(l.startswith("Calendario 2027A") or l.startswith("Exámenes supletorios") for l in lineas)


def test_los_parciales_virtuales_se_responden_con_la_linea_del_documento():
    pregunta = "cuando son los parciales del primer semestre virtual"
    pedido = _resolver(pregunta, [])

    respuesta = cc.undated_answer(pedido, [CONTEXTO], pregunta)

    assert respuesta == (
        "En el primer semestre de 2027 (2027A), pregrado virtual, parciales (primer parcial, segundo parcial y "
        "tercer parcial o examen final): no tienen fecha en el calendario académico; las define cada Dirección "
        "de programa con su cronograma interno."
    )


def test_los_supletorios_virtuales_no_usan_la_linea_sin_fecha():
    pregunta = "cuando son los supletorios del primer parcial del primer semestre virtual"
    pedido = _resolver(pregunta, [])

    assert cc.undated_answer(pedido, [CONTEXTO], pregunta) is None


def test_el_proximo_semestre_se_cambia_por_el_periodo_en_la_pregunta():
    resultado = _resolver("cuándo inician las clases el próximo semestre presencial", [])

    assert resultado.question.startswith("¿cuándo inician las clases el primer semestre de 2027 presencial?")


def test_sin_lineas_de_la_actividad_no_hay_contexto():
    pedido = _resolver("hasta cuando hay adiciones en virtual del primer semestre", [])
    lineas = cc.relevant_context(CONTEXTO, pedido, "hasta cuando hay adiciones en virtual del primer semestre")

    assert not cc.covers_activity([lineas], "hasta cuando hay adiciones en virtual del primer semestre")
    assert cc.covers_activity([CONTEXTO], "hasta cuando hay adiciones en el primer semestre presencial")


@pytest.mark.parametrize("pregunta, aclaracion", [
    ("cuando me matriculo", cc.ASK_PERIOD),
    ("ya empezó la matrícula ordinaria del primer semestre?", cc.ASK_ENROLLMENT_SHARE),
    ("cuando habilito", cc.ASK_BOTH),
])
def test_los_verbos_tambien_piden_una_fecha(pregunta, aclaracion):
    assert _resolver(pregunta, []).clarification == aclaracion


def test_el_semestre_mal_escrito_se_entiende():
    resultado = _resolver("cuando inisian las clases del segundo smestre presencial", [])

    assert resultado.clarification is None
    assert resultado.code == "2027B"


def test_las_vacaciones_de_mitad_de_ano_no_tienen_fecha():
    assert _resolver("cuando son las vacaciones de mitad de año", []).fixed_answer == cc.MIDYEAR_ANSWER
    assert _resolver("cuando empiezan los cursos vacacionales", []).period == cc.INTERSEMESTER


def test_los_parciales_sin_numero_piden_los_tres():
    assert _resolver("cuando son los parciales del primer semestre presencial", []).question.endswith(cc.ALL_EXAMS_HINT)
    assert cc.ALL_EXAMS_HINT not in _resolver("cuando es el primer parcial del primer semestre presencial", []).question


def test_medicina_de_primeros_semestres_usa_el_calendario_general():
    pregunta = "cuando inician clases de medicina primer semestre presencial"
    pedido = _resolver(pregunta, [])
    contexto = "Medicina quinto y sexto año, Pampalinda y Palmira, periodo A 2027: del 4 de enero al 20 de junio de 2027.\n" + CONTEXTO

    assert cc.GENERAL_MEDICINE_HINT in pedido.question
    assert "Medicina quinto" not in cc.relevant_context(contexto, pedido, pregunta)


def test_un_ano_que_el_calendario_no_trae_tiene_respuesta_fija():
    pregunta = "cuando terminan las clases del segundo semestre de 2026 presencial"
    pedido = _resolver(pregunta, [])

    assert cc.missing_period_answer(pedido, [CONTEXTO], pregunta) == (
        "El calendario académico que tengo no trae fechas del segundo semestre de 2026 (2026B). "
        "Puedes revisar www.usc.edu.co."
    )
    pedido_2027 = _resolver("cuando terminan las clases del segundo semestre presencial", [])
    assert cc.missing_period_answer(pedido_2027, [CONTEXTO], "x") is None


def test_el_verbo_se_cambia_por_la_actividad_y_la_inscripcion_no_pide_modalidad():
    habilito = _resolver("cuando habilito en el primer semestre virtual", [])
    inscribo = _resolver("hasta cuando me inscribo para el segundo semestre", [])

    assert habilito.question.startswith("¿cuando hago las habilitaciones en el primer semestre virtual?")
    assert inscribo.clarification is None
    assert inscribo.question.startswith("¿hasta cuando hago la inscripción para el segundo semestre?")


def test_la_inscripcion_con_ano_no_pregunta_el_semestre():
    assert _resolver("quiero entrar a la universidad en 2028, hasta cuando me puedo inscribir", []) is None
    assert _resolver("hasta cuando hay inscripciones", []).clarification == cc.ASK_PERIOD
