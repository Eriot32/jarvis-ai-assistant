"""Single source of truth for the application version.

One version per release: bump this value in a dedicated release commit,
not for every work commit. Jarvis.spec reads this file so built
executables and setup installers report the same value.
"""

__version__ = '0.2.6'
