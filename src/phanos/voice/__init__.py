"""Voice integration — LiveKit-backed audio I/O sharing the same Chat brain.

The package is split into:

* ``broadcaster`` — fans the events from one in-flight ``Chat.send`` generator
  to multiple subscribers (the text WebSocket and the voice agent worker).
* ``registry`` — process-wide ``SessionRegistry`` keyed by session_id, owning
  one ``ChatHandle`` (Chat + turn lock + broadcaster) per session.
* ``token`` — LiveKit JWT minting.
* ``agent`` — the LiveKit Agents worker, run as a separate process. Imports
  ``livekit-agents`` lazily; the rest of the package has no LiveKit dependency.
"""
