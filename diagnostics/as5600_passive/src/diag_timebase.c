#include "diag_timebase.h"

#include <stddef.h>

void diag_timebase_reset(diag_timebase_t *timebase)
{
    if (timebase == NULL)
    {
        return;
    }

    timebase->previous_raw_us = 0U;
    timebase->extended_us = 0U;
    timebase->initialized = false;
}

uint64_t diag_timebase_update(diag_timebase_t *timebase, uint32_t raw_us)
{
    if (timebase == NULL)
    {
        return 0U;
    }

    if (!timebase->initialized)
    {
        timebase->previous_raw_us = raw_us;
        timebase->extended_us = raw_us;
        timebase->initialized = true;
        return timebase->extended_us;
    }

    timebase->extended_us += (uint32_t)(raw_us - timebase->previous_raw_us);
    timebase->previous_raw_us = raw_us;
    return timebase->extended_us;
}
