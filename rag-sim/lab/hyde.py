# -*- coding: utf-8 -*-
"""HyDE (Hypothetical Document Embeddings).

질문은 짧고 문서는 길다. 질문 벡터와 문서 벡터는 같은 공간에 있어도 문체와 길이가 달라
거리가 멀게 나오기 쉽다. HyDE는 LLM에게 "그럴듯한 답변"을 먼저 쓰게 하고, 질문 대신 그
가상 답변을 임베딩해 검색한다. 가상 답변의 사실이 틀려도 괜찮다. 문서와 비슷한 어휘와
문체를 갖는 것이 목적이다.

적재한 문서가 영문이므로 가상 답변도 영문으로 쓰게 한다. 한국어 질문도 영문 문서와
같은 언어로 비교된다.
"""

from . import llm

PROMPT = """Write a short passage in English that directly answers the question below.
The question may be written in Korean or another language, but your passage MUST be
written entirely in English.
Write it as if it were an excerpt from a technical document or application note:
3 to 5 sentences, factual tone, using the terminology such a document would use.
If you are not sure, write the most plausible answer. Do not mention uncertainty,
do not address the reader, and do not repeat the question.

Question: {question}

English passage:"""

MAX_TOKENS = 300


def hypothetical(question):
    """질문 → 영문 가상 답변."""
    return llm.generate(PROMPT.format(question=question), max_tokens=MAX_TOKENS)
