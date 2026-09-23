"""Application use cases.

Each module in this package orchestrates a single bounded user-facing
operation. Use cases depend only on ports from `src.application.interfaces`
and on the domain — never on adapters or infrastructure directly.
"""