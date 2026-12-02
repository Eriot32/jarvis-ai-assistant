"""Single source of truth for the application version.

One version per release: bump this value in a dedicated release commit,
not for every work commit. s1lf1.spec reads this file so built
executables and setup installers report the same value.
"""

__version__ = '2.3.16'

