"""Typed tools: the only code paths an autonomous action may take.

Every tool here is the thing CLAUDE.md golden rule 3 means by "a typed tool
and a policy check": permissions are fixed in code, independent of anything a
model produced. ``app.tools.send`` is the one send path (see its module
docstring and ``scripts/lint/boundaries.py``'s ``SEND_ALLOWED``).
"""
