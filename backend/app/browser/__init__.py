"""Flow's own browser: Edge with a profile of its own, over CDP (3.0, PLAN §4).

Never the user's browser and never their sign-ins. Nothing here is imported
when the server starts (tests/test_light_startup.py).

- ``session``: what the browser tools need from a browser (the contract).
"""
