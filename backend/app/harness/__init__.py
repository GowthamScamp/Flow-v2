"""Flow's agent harness: the engine both modes run on (docs/v3/PLAN.md, D1).

``core`` runs one user turn as a sequence of rounds (a model call and the tools
it asks for) with named hook points between them; ``extensions`` are Flow's
safeguards on those points. The design follows Pi's agent loop
(earendil-works/pi, v1.5.2); the code is Flow's own.
"""
