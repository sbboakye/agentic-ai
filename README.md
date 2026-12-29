# Agentic AI

Small projects for learning how programs built on AI (artificial intelligence) models work.

## Reflection: a model that corrects its own work

[**Question-to-query writer**](reflection/query-to-question-writer/README.md) turns a plain question into a database query, then lets the model review and correct it. The project measures whether that review helps.

[![Animation: the first query finds 0 completed orders because it guesses the wrong status code. The model sees the result, corrects the code, and the second query finds 693.](reflection/query-to-question-writer/docs/loop.svg)](reflection/query-to-question-writer/README.md)
