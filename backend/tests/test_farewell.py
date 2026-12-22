import pytest

from app.rag.farewell import ends_conversation


@pytest.mark.parametrize("mensaje", [
    "vale gracias, termina la conversacion",
    "adiós",
    "chao Sara, gracias",
    "gracias, eso es todo",
    "hasta luego",
    "terminar conversación",
    "ya me voy, muchas gracias",
    "cierra el chat porfa",
])
def test_la_despedida_cierra_la_conversacion(mensaje):
    assert ends_conversation(mensaje)


@pytest.mark.parametrize("mensaje", [
    "gracias",
    "chao, ¿y cuándo empiezan las clases?",
    "hasta cuando hay inscripciones",
    "daniela",
    "cuando termina el semestre",
    "adiós, pero antes necesito saber las fechas de matrícula del segundo semestre presencial y de los intersemestrales",
])
def test_lo_que_no_es_despedida_no_la_cierra(mensaje):
    assert not ends_conversation(mensaje)
