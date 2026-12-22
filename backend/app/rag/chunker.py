import re
from collections import Counter

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import settings

# Orden de corte: parrafo -> frase -> clausula -> palabra -> caracter.
# Al preferir '. ', '? ', '! ' los chunks terminan en frases completas.
SEPARATORS = ["\n\n", ". ", "? ", "! ", "; ", ", ", " ", ""]

# Lineas del borde de cada pagina donde se buscan encabezados y pies. Contadas en toda la
# pagina, el final de una linea partida ("de 2027.") se repetia en 4 de 6 paginas del
# calendario y se borraba como pie; en la guia se borraba el titulo "REQUISITOS".
EDGE_LINES = 3


class Chunker:
    """Divide el texto en chunks respetando frases (RecursiveCharacterTextSplitter)."""

    def __init__(self, chunk_size: int | None = None, chunk_overlap: int | None = None) -> None:
        # Los tamanos salen de la config; los parametros permiten sobreescribirlos en pruebas.
        # Se compara contra None y no por verdad: un solape de 0 es un valor valido que
        # con `or` se confundiria con "no indicado".
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size if chunk_size is not None else settings.CHUNK_SIZE,
            chunk_overlap=chunk_overlap if chunk_overlap is not None else settings.CHUNK_OVERLAP,
            separators=SEPARATORS,
            keep_separator="end",
        )

    def split(self, text: str) -> list[str]:
        return self.splitter.split_text(self._reflow(text))

    def split_pages(self, pages: list[str]) -> list[Document]:
        """Trocea cada pagina por separado y conserva su numero en metadata['page'] (1-indexado)."""
        cleaned = self._strip_repeated_lines(pages)
        texts: list[str] = []
        metadatas: list[dict] = []
        for page_number, page_text in enumerate(cleaned, start=1):
            reflowed = self._reflow(page_text)
            if reflowed:
                texts.append(reflowed)
                metadatas.append({"page": page_number})
        return self.splitter.create_documents(texts, metadatas=metadatas)

    @staticmethod
    def _strip_repeated_lines(pages: list[str]) -> list[str]:
        """Quita headers/footers: lineas del borde repetidas en la mayoria de paginas, conservando la 1a aparicion."""
        if len(pages) < 2:
            return pages
        edges = [Chunker._edge_positions(page) for page in pages]
        counts: Counter[str] = Counter()
        for page, positions in zip(pages, edges):
            lines = page.splitlines()
            counts.update({lines[i].strip() for i in positions})
        threshold = max(2, round(len(pages) * 0.5))
        boilerplate = {line for line, count in counts.items() if count >= threshold}

        seen: set[str] = set()
        result: list[str] = []
        for page, positions in zip(pages, edges):
            kept: list[str] = []
            for index, line in enumerate(page.splitlines()):
                key = line.strip()
                if index in positions and key in boilerplate:
                    if key in seen:  # duplicado -> se descarta
                        continue
                    seen.add(key)  # primera aparicion -> se conserva
                kept.append(line)
            result.append("\n".join(kept))
        return result

    @staticmethod
    def _edge_positions(page: str) -> set[int]:
        """Indices de las primeras y ultimas EDGE_LINES lineas con texto, salvo las que continuan la anterior.

        Una linea partida cae a veces en el borde: "...hasta el 25 de agosto de" / "2027." al
        final de la pagina. Con "2027." en el borde de 4 de 9 paginas, se borraba como pie.
        """
        lines = page.splitlines()
        filled = [i for i, line in enumerate(lines) if line.strip()]
        edges = filled[:EDGE_LINES] + filled[-EDGE_LINES:]
        previous = {current: before for before, current in zip(filled, filled[1:])}
        return {
            i for i in edges if i not in previous or not Chunker._continues(lines[previous[i]], lines[i])
        }

    @staticmethod
    def _continues(before: str, line: str) -> bool:
        """Si la linea sigue la frase de la anterior: esta no la termina y aquella no empieza una nueva."""
        unfinished = not re.search(r"[.:;!?)\]»\"]\s*$", before)
        return unfinished and bool(re.match(r"\s*[a-záéíóúñü0-9(]", line))

    @staticmethod
    def _reflow(text: str) -> str:
        """Une los saltos de linea de line-wrap (conservando parrafos) para no cortar frases."""
        text = re.sub(r"[ \t]+", " ", text)  # espacios/tabs -> un espacio
        text = re.sub(r" *\n *", "\n", text)  # limpiar espacios alrededor de saltos
        text = re.sub(r"\n{2,}", "\n\n", text)  # 2+ saltos -> parrafo
        text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)  # salto simple (line-wrap) -> espacio
        text = re.sub(r" {2,}", " ", text)
        return text.strip()
