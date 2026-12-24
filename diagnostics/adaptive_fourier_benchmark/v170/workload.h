#ifndef STAGE8C_V170_WORKLOAD_H
#define STAGE8C_V170_WORKLOAD_H

#include "offline_pipeline.h"
#include <math.h>
#include <stdint.h>

static inline void benchmark_input(uint32_t n, offline_input_t *in)
{
    in->time_s = (double)n * 0.005;
    in->theta_rad = 0.6 * cos(5.2 * in->time_s);
    in->target_deg = n % 2000U < 1000U ? 40 : 25;
    in->stroke_mm = 7.5;
    in->mode = n % 4000U < 2000U ? 5 : 3;
    in->regulator_enabled = n % 1200U >= 600U;
    in->protection_enabled = 1;
    in->reset = n == 0U;
}

static inline int interval_valid(uint32_t start_us, uint32_t end_us)
{
    return end_us - start_us < 25000000U;
}

#endif
