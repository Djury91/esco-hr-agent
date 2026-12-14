"""The tools of the agent (DESIGN 7, 17): no I/O but the catalogue, the calendars and the outbox.

They are deterministic code. Only `questions.py` calls the model, and it checks every answer.
The outbox is a mock: a SQLite file under `app-state`, never a mail server.
"""
