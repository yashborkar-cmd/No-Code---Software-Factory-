"""M04 agents: seven small, stateless classes with typed input and output.

Agents call the LLM only through `ctx.gateway`, never call each other, never write tickets
and never run code. Deterministic rules decide wherever they can.
"""
