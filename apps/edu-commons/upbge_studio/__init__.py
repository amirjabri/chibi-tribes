"""UPBGE 0.50 (Blender 5.0) studio for the HD-2D pelican-on-a-bicycle demo.

* :mod:`pelican_sprite_gen` — pure-stdlib PNG writer for the 256x64 sprite sheet.
* :mod:`build_pelican_hd2d` — headless scene builder → ``assets/pelican_hd2d.blend``.
* :mod:`pelican_component` — the ``KX_PythonComponent`` plus its pure-Python
  :class:`PelicanSimState` core (unit-tested without Blender).
* :mod:`attach_pelican_component` — interactive one-click register (UPBGE's
  logic operators cannot run headless in 0.50.1).
* ``run_pelican_demo.sh`` — build-if-missing + launch, with ``PYTHONPATH`` and
  ``EDU_SERVER_URL`` wired for UPBGE's bundled Python 3.11.

Nothing in this package is imported by ``edu_commons``: it runs inside UPBGE's
own interpreter (stdlib + ``bpy``/``bge``/``blf``/``mathutils`` + ``edu_sdk``).
"""
