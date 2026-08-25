"""Pluggable web-search providers.

A ``SearchProvider`` protocol plus adapters for Tavily, SearXNG, Perplexica,
and DuckDuckGo, a ``FallbackSearchProvider`` that chains them, and a mock for
tests. Nothing is exported from here -- call sites import the module they
need so an unused adapter is never imported into a running process.
"""
