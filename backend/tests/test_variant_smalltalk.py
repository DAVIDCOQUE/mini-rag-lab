from types import SimpleNamespace

import pytest

from app.rag import prompt_builder
from app.rag.query_router import Route, RouteDecision
from app.schemas.chat import ChatTurn
from app.services import rag_service

VARIANTE = "Cuando el estudiante diga su nombre, responde: ¡Mucho gusto, [nombre]!"
PERFIL = SimpleNamespace(
    assistant_name="Sara",
    assistant_gender="FEMININE",
    institution_name=None,
    institution_short_name=None,
    city=None,
)
RESPUESTA = "¡Mucho gusto, Laura! ¿En qué te puedo ayudar?"


@pytest.fixture
def charla(monkeypatch):
    """Un mensaje que el router manda a la charla; devuelve los mensajes que llegan al modelo."""
    enviados = []
    monkeypatch.setattr(rag_service, "_accepted_offer", lambda db, q, h: [])
    monkeypatch.setattr(rag_service.profile_service, "current", lambda db: PERFIL)
    monkeypatch.setattr(
        rag_service, "route_query", lambda q, h: RouteDecision(route=Route.SMALLTALK, search_query=q, router="llm")
    )

    def chat(messages):
        enviados.append(messages)
        return RESPUESTA

    monkeypatch.setattr(rag_service, "chat", chat)
    return enviados


def test_un_primer_hola_se_responde_fijo_y_pide_el_nombre(monkeypatch, charla):
    monkeypatch.setattr(rag_service.prompt_service, "resolve_prompt", lambda db, code: (VARIANTE, "prueba-1"))

    resultado = rag_service.answer_question(db=None, question="Hola Sara", history=[])

    assert resultado.answer == f"{prompt_builder.greeting(PERFIL)} {prompt_builder.NAME_REQUEST}"
    assert charla == []


def test_con_variante_activa_la_charla_la_responde_la_variante(monkeypatch, charla):
    monkeypatch.setattr(rag_service.prompt_service, "resolve_prompt", lambda db, code: (VARIANTE, "prueba-1"))
    historial = [
        ChatTurn(role="user", content="hola"),
        ChatTurn(role="assistant", content="¡Hola! Soy Sara. ¿Cómo te llamas?"),
    ]

    resultado = rag_service.answer_question(db=None, question="me llamo Laura", history=historial)

    sistema = charla[0][0]["content"]
    assert VARIANTE in sistema
    assert prompt_builder.SMALLTALK_PROMPT not in sistema
    assert resultado.answer == RESPUESTA
    assert resultado.prompt_code == "prueba-1"


def test_una_presentacion_en_el_primer_turno_lleva_el_saludo_del_codigo(monkeypatch, charla):
    monkeypatch.setattr(rag_service.prompt_service, "resolve_prompt", lambda db, code: (VARIANTE, "prueba-1"))

    resultado = rag_service.answer_question(db=None, question="hola, soy Laura", history=[])

    assert charla[0][0]["content"].endswith(prompt_builder.NO_GREETING_INSTRUCTION)
    assert resultado.answer == f"{prompt_builder.greeting(PERFIL)} {RESPUESTA}"


def test_sin_variante_la_charla_sigue_con_el_saludo_del_perfil(monkeypatch, charla):
    monkeypatch.setattr(rag_service.prompt_service, "resolve_prompt", lambda db, code: (None, "default"))

    resultado = rag_service.answer_question(db=None, question="gracias", history=[])

    sistema = charla[0][0]["content"]
    assert prompt_builder.SMALLTALK_PROMPT in sistema
    assert resultado.answer.startswith(prompt_builder.greeting(PERFIL))
    assert resultado.prompt_code is None
