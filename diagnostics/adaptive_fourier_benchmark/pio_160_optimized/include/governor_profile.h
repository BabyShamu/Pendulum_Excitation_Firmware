#ifndef GOVERNOR_PROFILE_H
#define GOVERNOR_PROFILE_H

#include <stdint.h>

typedef struct {
    uint64_t calls, held, root_calls, root_iterations, exp_calls, log_calls;
    uint64_t governor_cycles, held_cycles, root_cycles, exp_cycles, log_cycles;
    uint32_t max_governor_cycles;
} governor_profile_totals_t;

extern governor_profile_totals_t governor_profile_totals[3];

#endif
