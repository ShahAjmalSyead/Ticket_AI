# Search methods compared

Made by `python -m evaluation.compare_retrieval` on 2026-12-28 with `gemini-embedding-2`, on the sample
documents. Reworded questions mean the same as a passage but use other words (`semantic_eval.json`).
Original questions are the ones of the RAG evaluation (`rag_eval.json`).

| Method | Reworded: right passage first | Reworded: in the top 4 | Reworded: may be used as evidence | Mean reciprocal rank | Original: recall@3 | Original: right document first | Off-topic questions that got evidence |
|---|---|---|---|---|---|---|---|
| Old: BM25 + word hashing | 2/15 | 9/15 | 3/15 | 0.32 | 0.83 | 10/12 | 1/9 |
| BM25 alone | 3/15 | 10/15 | 3/15 | 0.39 | 0.83 | 10/12 | 1/9 |
| ChromaDB + Gemini alone | 10/15 | 15/15 | 15/15 | 0.81 | 1.00 | 10/12 | 5/9 |
| New: BM25 + ChromaDB + Gemini | 10/15 | 15/15 | 15/15 | 0.80 | 1.00 | 10/12 | 5/9 |

Reworded questions without the right passage in the top 4:

- Old: BM25 + word hashing: locked-out, colleagues, where-package, coupon, changed-mind, new-plastic
- BM25 alone: new-mailbox, colleagues, where-package, coupon, new-plastic
- ChromaDB + Gemini alone: none
- New: BM25 + ChromaDB + Gemini: none
