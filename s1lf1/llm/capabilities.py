"""Canonical capability declaration (M2.1 §3).

Capabilities are stated at provider level with model-level refinement where
official documentation or the provider's catalog provides evidence. No
capability may be claimed without evidence.
"""

# Sentinel for "unknown" capability — distinct from False.
UNKNOWN = None


class ProviderCapabilities:
    """What an integration can do. Streaming/vision are declared, not claimed."""

    __slots__ = ('provider', 'tool_calling_default', 'supports_base_url_override',
                 'streaming', 'vision')

    def __init__(self, provider, tool_calling_default,
                 supports_base_url_override=True, streaming=False, vision=False):
        self.provider = provider
        self.tool_calling_default = tool_calling_default
        self.supports_base_url_override = supports_base_url_override
        self.streaming = streaming
        self.vision = vision

    def tool_calling_for_model(self, model):
        """True/False/UNKNOWN(None) for one model id. Providers with
        model-dependent support override this."""
        return self.tool_calling_default
