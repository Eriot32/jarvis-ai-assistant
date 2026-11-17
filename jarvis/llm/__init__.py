"""Provider-agnostic LLM integrations for J.A.R.V.I.S.

Every provider adapter translates between J.A.R.V.I.S.'s canonical
message/response contract (``jarvis.llm.base``) and its native API format.
The agent core, tool registry, and UI only ever see canonical types.
"""
