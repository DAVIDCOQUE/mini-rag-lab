from datetime import date

from app.rag import calendar_days as cd

HOY = date(2026, 12, 22)

CALENDARIO = "\n".join([
    "PERIODO 2027A (PRIMER SEMESTRE DE 2027) – PREGRADO PRESENCIAL",
    "Calendario 2027A (primer semestre de 2027), pregrado presencial – Inicio de clases: 1 de febrero de 2027.",
    "Calendario 2027A (primer semestre de 2027), pregrado presencial – Finalización de clases: 22 de mayo de 2027.",
    "Calendario 2027A (primer semestre de 2027), pregrado presencial – Matrícula académica ordinaria (100%): del 20 de diciembre de 2026 hasta el 20 de enero de 2027.",
    "Calendario 2027A (primer semestre de 2027), pregrado presencial – Adiciones: hasta el 10 de febrero de 2027.",
    "Calendario 2027A (primer semestre de 2027), pregrado presencial – Primer parcial: del 1 al 13 de marzo de 2027.",
    "Calendario 2027A (primer semestre de 2027), Facultad de Salud – Las adiciones están sujetas a la programación de rotaciones.",
    "Calendario 2027A (primer semestre de 2027), pregrado virtual – Inicio de clases: 1 de febrero de 2027.",
    "Calendario 2027A (primer semestre de 2027), pregrado virtual – Finalización de actividades académicas (fin de clases): 22 de mayo de 2027.",
    "Calendario 2027A (primer semestre de 2027), pregrado virtual – Parciales (primer parcial, segundo parcial y tercer parcial o examen final): no tienen fecha en el calendario académico.",
    "Calendario 2027A (primer semestre de 2027), pregrado virtual – Matrícula académica: sujeta a las mismas fechas de matrícula académica de los programas presenciales del periodo 2027A.",
    "Calendario periodo C 2027 (cursos intersemestrales), pregrado – Inicio de clases: 21 de junio de 2027.",
    "Calendario periodo C 2027 (cursos intersemestrales), pregrado – Finalización de clases: 17 de julio de 2027.",
    "Calendario 2027B (segundo semestre de 2027), pregrado presencial – Inicio de clases: 2 de agosto de 2027.",
    "Calendario 2027B (segundo semestre de 2027), pregrado presencial – Finalización de clases: 20 de noviembre de 2027.",
    "Calendario 2027B (segundo semestre de 2027), pregrado presencial – Matrícula académica ordinaria (100%): del 20 de junio hasta el 21 de julio de 2027.",
    "Calendario 2027B (segundo semestre de 2027), pregrado presencial – Inducción de estudiantes de primer semestre: 29 y 30 de julio de 2027.",
    "Calendario de admisión 2027B (segundo semestre de 2027), pregrado presencial y virtual – Inscripciones a primer semestre: del 4 de marzo hasta el 31 de agosto de 2027.",
    "Inicio de clases de pregrado en 2027, todos los periodos: 2027A presencial: 1 de febrero de 2027.",
])


def _respuesta(pregunta):
    assert cd.asks_about_day(pregunta)
    return cd.answer(pregunta, [CALENDARIO], HOY)


def test_las_lineas_se_leen_con_sus_rangos():
    eventos = {(e.code, e.activity): e for e in cd.parse([CALENDARIO, CALENDARIO])}

    matricula = eventos[("2027a", "Matrícula académica ordinaria (100%)")]
    assert (matricula.start, matricula.end) == (date(2026, 12, 20), date(2027, 1, 20))
    assert matricula.modality == "presencial y virtual"
    assert eventos[("2027a", "Adiciones")].start is None
    induccion = eventos[("2027b", "Inducción de estudiantes de primer semestre")]
    assert (induccion.start, induccion.end) == (date(2027, 7, 29), date(2027, 7, 30))
    assert not any("Parciales" in activity for _, activity in eventos)


def test_entre_periodos_no_hay_clases_y_dice_cuales_rodean_el_dia():
    respuesta = _respuesta("el 20 de julio hay clase?")

    assert respuesta.startswith(
        "El martes 20 de julio de 2027 no hay clases de pregrado: las clases de los cursos intersemestrales "
        "(periodo C 2027) terminan el 17 de julio de 2027 y las del segundo semestre de 2027 (2027B) "
        "empiezan el 2 de agosto de 2027."
    )
    assert "Matrícula académica ordinaria (100%), segundo semestre de 2027 (2027B), presencial: del 20 de junio" in respuesta
    assert "Inscripciones" not in respuesta
    assert respuesta.endswith(cd.NO_HOLIDAYS)


def test_dentro_del_semestre_dice_el_periodo_y_lo_que_pasa_ese_dia():
    respuesta = _respuesta("qué pasa el 10 de febrero")

    assert "dentro del periodo de clases del primer semestre de 2027 (2027A), presencial y virtual" in respuesta
    assert "- Adiciones, primer semestre de 2027 (2027A), presencial: hasta el 10 de febrero de 2027." in respuesta


def test_el_domingo_lo_advierte():
    assert "Es domingo" in _respuesta("hay clase el 7 de marzo")


def test_sin_ano_es_el_proximo_que_llega():
    assert _respuesta("el 24 de diciembre hay clase?").startswith("El jueves 24 de diciembre de 2026 no hay clases")


def test_el_mes_lista_lo_que_cae_en_el():
    respuesta = _respuesta("qué fechas importantes hay en febrero de 2027")

    assert respuesta.startswith("En febrero de 2027, el calendario académico trae:")
    assert "Inicio de clases, primer semestre de 2027 (2027A), presencial y virtual: 1 de febrero de 2027." in respuesta
    assert "Primer parcial" not in respuesta


def test_lo_que_no_es_un_dia_no_se_toca():
    assert not cd.asks_about_day("cuando es la matricula de enero")
    assert not cd.asks_about_day("hasta cuando cancelo el semestre")
    assert cd.answer("el 31 de febrero hay clase", [CALENDARIO], HOY) is None
    assert cd.answer("el 20 de julio hay clase", ["sin calendario"], HOY) is None
