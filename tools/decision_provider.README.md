# Jev decision adapter

`decision_provider.py` follows the official TypeSafe Choice request/response schema:
https://api.typesafe.ai/openapi.json (checked 2026-11-20).

No API call occurs on import or construction. A real call occurs only on `JevProvider.decide()` when no injected transport is supplied. Set `TYPESAFE_API_KEY` in the process environment for an authorized live experiment; do not store it in source files. `model` is configurable; pin an available model version for measured experiments rather than relying on a mutable alias.

Inputs: an engine snapshot containing step/configuration version, 1..255 named candidate descriptions, a fallback candidate, a soft response deadline and confidence threshold. Outputs retain state step/version, chosen candidate, provider/fallback source, reason and elapsed time. Candidate actions must first come from the engine's allowed-action set. The caller must validate freshness and invoke the corresponding engine command; the adapter itself does not actuate signals.

Low confidence, late completion, malformed responses and transport errors select the caller's fallback. A fallback must itself be valid for the current engine state; model confidence is not a guarantee of traffic safety or task calibration. Response choice/probabilities are checked for membership, finite values and a consistent distribution. Credentials are sent only to the fixed official HTTPS endpoint, redirects are disabled, response size is capped and provider error messages omit secrets and server bodies.

The HTTP timeout is a transport timeout, not a hard wall-clock deadline. Late responses are discarded, but blocking DNS/socket behavior means hard real-time completion is not promised. For bounded engine response, execute remote inference outside the simulation thread and enforce the controller's independent deadline. Multi-junction optimization and prediction are not implemented here.

Tests: `python -m unittest discover -s tests/decision -v` uses injected transport responses only. No cloud calls, live accuracy claims, latency benchmark or cost measurement have been performed.
