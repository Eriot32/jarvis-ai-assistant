"""Provider adapters. Each adapter owns exactly three responsibilities:
serialize canonical messages, serialize canonical tool schemas, and call its
API to produce a validated canonical LLMResponse (M2.1 §1.3)."""
