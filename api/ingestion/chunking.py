from typing import List

from agno.knowledge.chunking.recursive import RecursiveChunking
from agno.knowledge.document.base import Document


class LosslessRecursiveChunking(RecursiveChunking):
    """
    RecursiveChunking sem perda de texto. No Agno 2.3.8, uma quebra nos primeiros `overlap` caracteres
    faz o proximo trecho comecar depois do fim do anterior, e o intervalo nunca e indexado.
    """

    def chunk(self, document: Document) -> List[Document]:
        if len(document.content) <= self.chunk_size:
            return [document]

        content = self.clean_text(document.content)
        chunks: List[Document] = []
        start = 0

        while start < len(content):
            end = min(start + self.chunk_size, len(content))

            if end < len(content):
                for separator in ("\n", "."):
                    position = content[start:end].rfind(separator)
                    # Uma quebra muito no comeco geraria um trecho menor que a sobreposicao
                    if position >= self.overlap:
                        end = start + position + 1
                        break

            number = len(chunks) + 1
            text = content[start:end]
            chunks.append(
                Document(
                    id=f"{document.id}_{number}" if document.id else None,
                    name=document.name,
                    meta_data={**document.meta_data, "chunk": number, "chunk_size": len(text)},
                    content=text,
                )
            )

            if end >= len(content):
                break
            # Nunca avanca alem do fim do trecho anterior
            next_start = end - self.overlap
            start = next_start if next_start > start else end

        return chunks
