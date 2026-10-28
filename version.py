"""Single source of truth for the application version.

Release convention: one patch bump per phase commit on this branch
(v0.2.0 first). Jarvis.spec reads this file so built executables and
setup installers report the same value.
"""

__version__ = '0.2.0'
