# Shared Module (`shared/`)

Shared Pydantic v2 schemas, enumerations, agent contracts, inter-module Python Protocols, domain events, constants, and security utilities used by all eight CodeLens AI teams.

## Rules
- Any change to `shared/contracts/` or `shared/schemas/` affects multiple teams and requires coordinated review.
- Never place database models, HTTP controllers, or provider-specific SDK calls inside `shared/`.
