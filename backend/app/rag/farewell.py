"""Despedidas que cierran la conversacion del quiosco.

Despues de un estudiante llega otro: si la conversacion sigue en pantalla, el siguiente ve
la anterior y Sara le habla con su contexto (el nombre, el periodo que se pidio). La
respuesta lleva end_conversation y el cliente la borra, como con "Terminar conversacion".
"""

import re
import unicodedata

_FAREWELL = re.compile(
    r"\b(adios|chao|chau|bye|hasta luego|hasta pronto|hasta manana|nos vemos|me voy|"
    r"eso (es|era|seria) todo|nada mas|"
    r"(termin|finaliz|cierr|cerr|acab)\w*\s+(la\s+|esta\s+|el\s+)?(conversacion|charla|sesion|chat))\b"
)
# Una despedida corta. Con pregunta o con mas texto, el estudiante sigue preguntando:
# "chao, ¿y cuando empiezan las clases?" se responde y no se cierra.
_MAX_WORDS = 12


def ends_conversation(message: str) -> bool:
    """Si el mensaje despide al asistente o pide terminar la conversacion."""
    text = _plain(message)
    if "?" in text or len(text.split()) > _MAX_WORDS:
        return False
    return bool(_FAREWELL.search(text))


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))
