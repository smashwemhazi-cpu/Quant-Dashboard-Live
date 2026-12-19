"""Automated fund core: regime, news blackout, bot roster and independence checks.

Pure functions and dataclasses with no network I/O, so every rule can be unit-tested
and reused by a Python execution service, a cTrader cBot bridge or the JARVIS agents.
See docs/FUND_ARCHITECTURE.md for how the pieces fit together.
"""
