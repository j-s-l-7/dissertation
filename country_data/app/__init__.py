"""What the viewer talks to: the local web API and the "Ask a question" chat.

    api              FastAPI routes under /api (`python -m country_data serve`, port 8000)
    company_browser  filtered, faceted company lists and per-company prices for the viewer
    chat             "Ask a question": Claude answers questions by calling read-only tools
    knowledge        the store-wide atlas and focus briefs the chat reads first
                     (`python -m country_data atlas`, rebuilt daily)

The viewer itself (Next.js) is in frontend/.
"""
