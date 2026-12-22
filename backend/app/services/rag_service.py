import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from qdrant_client.models import ScoredPoint
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.assistant_profile import AssistantProfile
from app.models.document import Document
from app.rag import calendar_clarifier, calendar_days, llm_router
from app.rag.form_matcher import FormMatcher, catalog_line, display_name, offered_in
from app.rag.llm_service import LLMError, chat
from app.rag.prompt_builder import (
    GENERAL_NOTICE,
    GENERAL_PROMPT,
    NO_ANSWER_MESSAGE,
    CONCEPT_FALLBACK_PROMPT,
    CREATOR_MESSAGE,
    OFF_TOPIC_MESSAGE,
    SMALLTALK_PROMPT,
    asks_about_creator,
    asks_about_forms,
    asks_form_catalog,
    form_catalog,
    asks_assistant_name,
    asks_for_form,
    asks_procedure,
    asks_specific_data,
    mentions_institutional_term,
    says_no_answer,
    Message,
    build_context_message,
    build_messages,
    greeting,
    greeting_asking_name,
    help_sentence,
    is_bare_greeting,
    identity_instructions,
    estimate_tokens,
    form_delivery,
    form_offer,
    is_affirmative,
    name_message,
    fit_history,
    institutional_instructions,
    variant_smalltalk_instructions,
    with_turn_instruction,
    without_unprompted_courtesy,
)
from app.rag.query_router import QueryRouter, Route, RouteDecision, expand_follow_up
from app.rag.retriever import Retriever
from app.schemas.chat import ChatTurn
from app.repositories import document_repository
from app.services import profile_service, prompt_service

logger = logging.getLogger("mini_rag_lab")

retriever = Retriever()
router = QueryRouter()
form_matcher = FormMatcher()

# Ventana que se deja libre para la respuesta del modelo al repartir el contexto.
ANSWER_RESERVE_TOKENS = 1024


def warm_up() -> None:
    """Deja listo lo que se inicializa perezosamente, antes de la primera consulta real.

    Sin esto lo paga el primer usuario: el cross-encoder tarda unos 3 s en cargar su
    modelo ONNX y el router de embeddings necesita embeber sus frases de ejemplo.
    Es best-effort: si un servicio esta caido, la app arranca igual y el fallo aparece
    cuando se use de verdad, con su mensaje propio.
    """
    try:
        retriever.qdrant_service.ensure_collection()
        vector = retriever.embedding_service.embed_query("calentamiento")
        router.classify(vector)
        if retriever.reranker is not None:
            retriever.reranker.rerank("calentamiento", ["texto de calentamiento"])
        logger.info("Calentamiento completado: reranker y router listos.")
    except Exception as exc:
        logger.warning("Calentamiento incompleto (%s); se hara en la primera consulta.", exc)


@dataclass
class RagOutcome:
    """Resultado de resolver una consulta, con el rastro de como se resolvio."""

    answer: str
    route: Route
    points: Sequence[ScoredPoint] = field(default_factory=list)
    route_scores: dict[str, float] = field(default_factory=dict)
    prompt_code: str | None = None
    generation_skipped: bool = False
    routing_ms: float | None = None
    retrieval_ms: float | None = None
    generation_ms: float | None = None
    # Que router decidio, por que, y con que pregunta se busco en los documentos.
    router: str | None = None
    route_reason: str | None = None
    search_query: str | None = None
    # Formatos descargables que encajan con la pregunta, con su similitud. Van aparte
    # de points: el asistente nunca responde con el contenido de un formato.
    forms: list[tuple[Document, float]] = field(default_factory=list)


def route_query(
    question: str, history: Sequence[ChatTurn] | None = None, mode: str | None = None
) -> RouteDecision:
    """Decide el camino con el router configurado; el de embeddings respalda al LLM."""
    return _keep_institutional_terms(_decide_route(question, history, mode), question)


def _decide_route(question: str, history: Sequence[ChatTurn] | None, mode: str | None) -> RouteDecision:
    if (mode or settings.ROUTER_MODE) == "llm":
        try:
            return llm_router.decide(question, history)
        except LLMError as exc:
            logger.warning("Router LLM no disponible (%s); se usa el de embeddings.", exc)

    search_query = expand_follow_up(question, history)
    vector = retriever.embedding_service.embed_query(search_query)
    route, scores = router.classify(vector)
    return RouteDecision(
        route=route, search_query=search_query, router="embedding", scores=scores, vector=vector
    )


def _keep_institutional_terms(decision: RouteDecision, question: str) -> RouteDecision:
    """Un termino del reglamento se busca en los documentos aunque el router diga general.

    Si la guia no lo cubre, se explica como concepto con su aviso (is_concept).
    """
    if decision.route is Route.GENERAL and mentions_institutional_term(question):
        decision.route = Route.INSTITUTIONAL
        decision.is_concept = True
        decision.reason = f"{decision.reason or ''} [termino del reglamento: se busca en los documentos]".strip()
    elif decision.route is not Route.INSTITUTIONAL and calendar_clarifier.mentions_calendar(question):
        # "¿Que significa 2027B?" iba a general y el modelo inventaba un "codigo de materia".
        decision.route = Route.INSTITUTIONAL
        decision.is_concept = False
        decision.reason = f"{decision.reason or ''} [calendario academico]".strip()
    elif decision.route in (Route.GENERAL, Route.OFF_TOPIC) and asks_about_forms(question):
        # No es un concepto: sin documentos que lo cubran no se explica de memoria.
        decision.route = Route.INSTITUTIONAL
        decision.is_concept = False
        decision.reason = f"{decision.reason or ''} [formatos de la universidad]".strip()
    return decision


def answer_question(
    db: Session,
    question: str,
    limit: int | None = None,
    prompt_code: str | None = None,
    history: Sequence[ChatTurn] | None = None,
) -> RagOutcome:
    """Resuelve una consulta eligiendo camino antes de gastar en recuperacion.

    Solo el camino institucional pasa por Qdrant y el reranker.

    history=None es una consulta suelta (/search): sin memoria ni saludo. Una lista,
    aunque este vacia, es una conversacion; vacia significa que empieza ahora.
    """
    top_k = limit or settings.CHAT_TOP_K

    # "Si" a un formato ofrecido: se entrega sin pasar por el router, que veria un
    # mensaje suelto sin tema.
    accepted = _accepted_offer(db, question, history)
    if accepted:
        return RagOutcome(
            answer=form_delivery(len(accepted)),
            route=Route.SMALLTALK,
            router="offer",
            forms=[(form, 1.0) for form in accepted],
        )

    # Una lectura por mensaje: lo que el administrador cambie se aplica al siguiente.
    profile = profile_service.current(db)

    # "¿Que formatos hay?" se lista con los formatos guardados: con lo que dice la guia, el
    # modelo repetia unos, omitia otros y anadia un QR que nadie habia pedido.
    if asks_form_catalog(question):
        lines = sorted(catalog_line(form) for form in document_repository.list_forms(db))
        if lines:
            return RagOutcome(
                answer=_with_greeting(form_catalog(lines), history, profile),
                route=Route.INSTITUTIONAL,
                router="forms",
            )

    # Una fecha del calendario sin periodo o sin modalidad se aclara antes de responder: el
    # modelo elegia un periodo cualquiera y lo daba como la respuesta. En /search no: sin
    # conversacion, la aclaracion no tendria respuesta.
    # "¿El 20 de julio hay clase?" se responde comparando las fechas del calendario en codigo:
    # el modelo contestaba con una razon inventada y omitia lo que pasaba ese dia.
    if history is not None and calendar_days.asks_about_day(question):
        day_answer = calendar_days.answer(question, retriever.qdrant_service.all_contents(), date.today())
        if day_answer:
            return RagOutcome(
                answer=_with_greeting(day_answer, history, profile),
                route=Route.INSTITUTIONAL,
                router="calendar-day",
                generation_skipped=True,
            )

    calendar = calendar_clarifier.resolve(question, history) if history is not None else None
    if calendar is not None and (calendar.clarification or calendar.fixed_answer):
        return RagOutcome(
            answer=_with_greeting(calendar.clarification or calendar.fixed_answer, history, profile),
            route=Route.INSTITUTIONAL,
            router="calendar",
            generation_skipped=True,
        )
    if calendar is not None:
        # Completa: se busca y se responde con la pregunta y el periodo exacto ("2027A").
        decision = RouteDecision(
            route=Route.INSTITUTIONAL,
            search_query=calendar.question,
            router="calendar",
            reason="pregunta del calendario con su periodo y modalidad",
        )
        return _institutional(
            db, calendar.question, top_k, prompt_code, decision, None, history, profile, calendar=calendar
        )

    if not settings.ROUTER_ENABLED:
        decision = RouteDecision(route=Route.INSTITUTIONAL, search_query=question, router="disabled")
        return _institutional(db, question, top_k, prompt_code, decision, None, history, profile)

    started = time.perf_counter()
    decision = route_query(question, history)
    routing_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "Router %s: '%s' -> %s (%.0f ms)", decision.router, question[:60], decision.route.value, routing_ms
    )

    if decision.route is Route.INSTITUTIONAL:
        return _institutional(db, question, top_k, prompt_code, decision, routing_ms, history, profile)

    trace = _trace(decision, routing_ms)

    # Fuera de ambito no merece una generacion: la respuesta no depende del mensaje.
    if decision.route is Route.OFF_TOPIC:
        return RagOutcome(answer=_with_greeting(OFF_TOPIC_MESSAGE, history, profile), **trace)

    if decision.route is Route.SMALLTALK and asks_about_creator(question):
        return RagOutcome(answer=_with_greeting(CREATOR_MESSAGE, history, profile), **trace)

    if decision.route is Route.SMALLTALK and asks_assistant_name(question):
        # En el primer turno el saludo ya dice el nombre: no se repite.
        first_turn = history is not None and not history
        answer = f"{greeting(profile)} ¿En qué te puedo ayudar?" if first_turn else name_message(profile)
        return RagOutcome(answer=answer, **trace)

    # Un primer "hola" tiene respuesta fija: saludo y nombre del estudiante, sin modelo.
    first_turn = history is not None and not history
    if decision.route is Route.SMALLTALK and first_turn and is_bare_greeting(question, profile.assistant_name):
        return RagOutcome(answer=greeting_asking_name(profile), **trace)

    # Con una variante activa, la charla (presentaciones, agradecimientos) la responde la
    # variante: es donde se escribe el trato al estudiante. Lo general no: una variante
    # pensada para "solo con el contexto" negaria responder lo que no depende de la guia.
    variant_body, variant_code = (
        prompt_service.resolve_prompt(db, prompt_code) if decision.route is Route.SMALLTALK else (None, None)
    )
    generation_started = time.perf_counter()
    if variant_body is not None:
        system_prompt = variant_smalltalk_instructions(variant_body)
    else:
        system_prompt = SMALLTALK_PROMPT if decision.route is Route.SMALLTALK else GENERAL_PROMPT
    # El saludo lo pone el codigo: dejado al modelo, se presentaba sin su nombre o
    # saludaba sin responder.
    answer = chat(
        _conversation(
            system_prompt, question, history, llm_greets=False, profile=profile, variant=variant_body is not None
        )
    )
    if decision.route is Route.GENERAL:
        # Aviso fijo: pedido en el prompt, el modelo lo omitia a veces.
        answer = f"{answer}\n\n{GENERAL_NOTICE}"
    answer = _with_greeting(answer, history, profile)
    return RagOutcome(
        answer=answer,
        prompt_code=variant_code if variant_body is not None else None,
        generation_ms=round((time.perf_counter() - generation_started) * 1000, 1),
        **trace,
    )


def _institutional(
    db: Session,
    question: str,
    top_k: int,
    prompt_code: str | None,
    decision: RouteDecision,
    routing_ms: float | None,
    history: Sequence[ChatTurn] | None,
    profile: AssistantProfile,
    calendar: calendar_clarifier.CalendarRequest | None = None,
) -> RagOutcome:
    """Camino completo: recuperar contexto y responder con el a la vista.

    Se busca con la pregunta del router (autonoma en los seguimientos), pero el modelo
    responde a la original: el historial le da el resto del contexto.
    """
    started = time.perf_counter()
    # El mismo vector sirve para buscar y para elegir formato: se calcula una sola vez.
    vector = decision.vector or retriever.embedding_service.embed_query(decision.search_query)
    points = retriever.search(decision.search_query, top_k, vector=vector)
    retrieval_ms = (time.perf_counter() - started) * 1000

    system_prompt, resolved_code = prompt_service.resolve_prompt(db, prompt_code)
    trace = _trace(decision, routing_ms)

    # Una pregunta del calendario ve solo las lineas de su periodo y su modalidad.
    chunks = [point.payload["content"] for point in points]
    if calendar is not None:
        missing = calendar_clarifier.missing_period_answer(calendar, chunks, question)
        chunks = [c for c in (calendar_clarifier.relevant_context(c, calendar, question) for c in chunks) if c]
        if not calendar_clarifier.covers_activity(chunks, question):
            chunks = []
        undated = missing or calendar_clarifier.undated_answer(calendar, chunks, question)
        if undated:
            return RagOutcome(
                answer=_with_greeting(undated, history, profile),
                points=points,
                prompt_code=resolved_code,
                generation_skipped=True,
                retrieval_ms=round(retrieval_ms, 1),
                **trace,
            )

    # Corte de calidad: sin contexto suficiente no se gasta una llamada al modelo ni se
    # le da pie a inventar sobre chunks irrelevantes.
    if (
        not points
        or not chunks
        or points[0].score < settings.CHAT_MIN_SCORE
        or len(points) < settings.CHAT_MIN_RESULTS
    ):
        logger.info(
            "Contexto insuficiente para '%s' (chunks=%d, top_score=%s); no se llama al LLM.",
            decision.search_query[:60],
            len(points),
            points[0].score if points else None,
        )
        answer = _with_greeting(_without_documents(decision, question, history, profile), history, profile)
        # Sin informacion no se ofrece formato: solo se entrega si lo pidio expresamente.
        # Sin respuesta tampoco hay codigo citado: decide la descripcion.
        forms = form_matcher.match(db, decision.search_query, vector) if asks_for_form(question) else []
        answer, delivered = _present_forms(answer, forms, question)
        return RagOutcome(
            answer=answer,
            points=points,
            prompt_code=resolved_code,
            generation_skipped=True,
            retrieval_ms=round(retrieval_ms, 1),
            forms=delivered,
            **trace,
        )

    generation_started = time.perf_counter()
    # El saludo del primer turno lo pone el codigo y al modelo se le pide no saludar: con el
    # prompt del repositorio ignoraba la instruccion de saludar (0 de 10 primeros turnos), y
    # con la regla de saludo de una variante saludaba sin responder la pregunta.
    messages = _conversation(
        institutional_instructions(system_prompt),
        build_context_message(question, chunks),
        history,
        llm_greets=False,
        profile=profile,
        variant=system_prompt is not None,
    )
    answer = without_unprompted_courtesy(chat(messages), question)
    forms = []
    # El modelo tambien puede concluir que el contexto no responde: mismo respaldo.
    if says_no_answer(answer):
        answer = _without_documents(decision, question, history, profile)
    else:
        forms = form_matcher.match(db, decision.search_query, vector, answer=answer, context="\n".join(chunks))
    answer = _with_greeting(answer, history, profile)
    answer, delivered = _present_forms(answer, forms, question)
    generation_ms = (time.perf_counter() - generation_started) * 1000
    logger.info(
        "Respuesta del modelo '%s' con el prompt '%s' en %.2fs",
        settings.LLM_MODEL,
        resolved_code,
        generation_ms / 1000,
    )

    return RagOutcome(
        answer=answer,
        points=points,
        prompt_code=resolved_code,
        retrieval_ms=round(retrieval_ms, 1),
        generation_ms=round(generation_ms, 1),
        forms=delivered,
        **trace,
    )


def _present_forms(
    answer: str, forms: list[tuple[Document, float]], question: str
) -> tuple[str, list[tuple[Document, float]]]:
    """Ofrece los formatos al final de la respuesta, o los entrega si el estudiante los pidio.

    Devuelve el texto y los formatos entregados: solo esos llevan QR.
    """
    if not forms:
        return answer, []
    if asks_for_form(question):
        return f"{answer}\n\n{form_delivery(len(forms))}", forms
    names = [display_name(form) for form, _ in forms]
    return f"{answer}\n\n{form_offer(names)}", []


def _accepted_offer(db: Session, question: str, history: Sequence[ChatTurn] | None) -> list[Document]:
    """Formatos que el asistente ofrecio en su ultimo mensaje, si ahora el estudiante acepta."""
    if not history or history[-1].role != "assistant" or not is_affirmative(question):
        return []
    return offered_in(document_repository.list_forms(db), history[-1].content)


def _without_documents(
    decision: RouteDecision, question: str, history: Sequence[ChatTurn] | None, profile: AssistantProfile
) -> str:
    """Respuesta cuando los documentos no cubren la pregunta.

    Un concepto general se explica con aviso fijo. Un dato de la universidad nunca se
    genera: en las pruebas el modelo invento la ubicacion de la Secretaria Academica.
    """
    if (
        not (settings.CHAT_CONCEPT_FALLBACK and decision.is_concept)
        or asks_specific_data(question)
        or asks_procedure(question)
    ):
        # A donde ir lo pone el perfil: es lo unico util cuando no hay respuesta.
        help_text = help_sentence(profile)
        return f"{NO_ANSWER_MESSAGE} {help_text}" if help_text else NO_ANSWER_MESSAGE
    messages = _conversation(CONCEPT_FALLBACK_PROMPT, question, history, llm_greets=False, profile=profile)
    return f"{chat(messages)}\n\n{GENERAL_NOTICE}"


def _trace(decision: RouteDecision, routing_ms: float | None) -> dict:
    """Campos de RagOutcome que describen como se enruto la consulta."""
    return {
        "route": decision.route,
        "route_scores": decision.scores,
        "routing_ms": round(routing_ms, 1) if routing_ms is not None else None,
        "router": decision.router,
        "route_reason": decision.reason,
        "search_query": decision.search_query,
    }


def _conversation(
    system_prompt: str,
    user_content: str,
    history: Sequence[ChatTurn] | None,
    llm_greets: bool = True,
    profile: AssistantProfile | None = None,
    variant: bool = False,
) -> list[Message]:
    """Mensajes para el LLM con todo el historial que quepa sin desbordar la ventana."""
    if profile is not None:
        system_prompt = f"{identity_instructions(profile)}\n\n{system_prompt}"
    system = with_turn_instruction(system_prompt, history, llm_greets, variant)
    room = (
        settings.LLM_NUM_CTX
        - ANSWER_RESERVE_TOKENS
        - estimate_tokens(system)
        - estimate_tokens(user_content)
    )
    turns = fit_history(
        history or [],
        min(settings.CHAT_HISTORY_MAX_TOKENS, room),
        settings.CHAT_HISTORY_ANSWER_CHARS,
    )
    return build_messages(system, user_content, turns)


def _with_greeting(message: str, history: Sequence[ChatTurn] | None, profile: AssistantProfile) -> str:
    """Antepone el saludo fijo en el primer turno, donde el modelo no saluda por si mismo."""
    if history is not None and not history:
        return f"{greeting(profile)} {message}"
    return message
