"""Live question research: find recent interview questions for a company and
role on the public web, and keep them in the database for mock interviews.

Buddy runs offline. This package is the only part that goes online, and only
inside a live window the operator opens by pressing "Go live" (see `live.py`).
Search goes to a SearXNG container started for the run and stopped after it,
with DuckDuckGo (`ddgs`) as the backup; no API key is used for either.
"""
