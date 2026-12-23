#ifndef DIAG_TIMEBASE_H
#define DIAG_TIMEBASE_H

#include <stdbool.h>
#include <stdint.h>

typedef struct
{
    uint32_t previous_raw_us;
    uint64_t extended_us;
    bool initialized;
} diag_timebase_t;

void diag_timebase_reset(diag_timebase_t *timebase);
uint64_t diag_timebase_update(diag_timebase_t *timebase, uint32_t raw_us);

#endif
