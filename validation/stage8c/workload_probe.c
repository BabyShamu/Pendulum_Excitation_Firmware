#include "workload.h"

void probe_input(uint32_t n, offline_input_t *out) { benchmark_input(n, out); }
int probe_interval(uint32_t start, uint32_t end) { return interval_valid(start, end); }
