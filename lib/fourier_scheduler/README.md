# Fourier coefficient scheduler

This standalone, stateless C library implements the validated LP3/LP5
amplitude-and-stroke coefficient lookup. It has no production call sites or
actuator interface. Its API reports invalid or unavailable inputs explicitly;
the unavailable-input policy is a candidate, not a Simscape rule.

See the [reference audit and validation](../../validation/fourier_scheduler/README.md)
for units, exact source provenance, tests, and limitations.
