"""The v1/v2 URP surface (octave topology, HSO packets, residual harness).

These modules are kept for the `/legacy` route, the v1/v2 compatibility API and
their own tests. Nothing in ``backend.glyphlang`` should import from here except
the small shared pieces that are scheduled to move into the kernel; importing
``backend`` no longer imports this package eagerly.
"""
