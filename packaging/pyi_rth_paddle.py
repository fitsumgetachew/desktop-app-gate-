"""PyInstaller runtime hook: let PaddlePaddle find its native libraries.

paddle/base/core.py locates ``paddle/libs`` through ``site.getsitepackages()``
and ``site.USER_SITE``. In a frozen app the site module is not initialised:
``getsitepackages`` is missing and ``USER_SITE`` is None, which made the import
fail with "sequence item 0: expected str instance, NoneType found". The bundle
root (``sys._MEIPASS``) is where PyInstaller placed ``paddle/libs``, so report
it as the one site directory.
"""
import site
import sys

_root = getattr(sys, "_MEIPASS", None)
if _root:
    if not hasattr(site, "getsitepackages"):
        site.getsitepackages = lambda prefixes=None: [_root]
    if getattr(site, "USER_SITE", None) is None:
        site.USER_SITE = _root
