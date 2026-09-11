"""API adapter layer — FastAPI routing glue.

This is a *driver* adapter: it translates HTTP requests into calls on
the application layer (via the container) and back. It contains no
business logic — only request/response mapping and HTTP concerns.
"""