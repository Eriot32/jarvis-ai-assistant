"""Provider-agnostic LLM integrations for S1LF1

Every provider adapter translates between S1LF1's canonical
message/response contract (``s1lf1.llm.base``) and its native API format.
The agent core, tool registry, and UI only ever see canonical types.
"""
