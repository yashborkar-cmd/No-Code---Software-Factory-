"""M05 orchestration: the LangGraph workflow that runs an epic end to end.

Only this package moves work. Its ticket service is the only writer of tickets; status
changes come from events and test results, never from an agent saying it is done.
"""
