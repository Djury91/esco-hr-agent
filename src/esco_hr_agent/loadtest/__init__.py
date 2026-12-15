"""Hardware profile, memory measurement and the run guard of the long measurements (T-29).

Everything that reads the host is read-only and has a timeout. A value that cannot be read is
`None`, never a guess and never an exception (DESIGN 12.2, 12.3, 16.1).
"""
