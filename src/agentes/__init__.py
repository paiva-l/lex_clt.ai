"""Motor de agentes do LexIA: Triagem → Pesquisa → Análise → Comunicação → Validação, coordenados por um Orquestrador.

Adaptado dos agentes do repositório da equipe (femathrl0/Lexai, `worker/evidencia/agentes`, main em 907e6f7, de
10/12/2026) para rodar sobre este repositório: a Pesquisa usa o `Recuperador` daqui (legislação EC 141,
jurisprudência e precedentes do TST, com reranker), a LLM é a do serviço (`clientes_llm`, OpenRouter ou Ollama) e a
Validação usa as regras dos agentes mais o validador v3 de `src/integracao/guardrails.py`, com o NLI desligado por
padrão. O motor v3.6 congelado continua o padrão do serviço; este entra com `LEXIA_MOTOR=agentes`.

O protótipo antigo (`src/multiagentes/`) fica como está, para reproduzir os notebooks 04.
"""
