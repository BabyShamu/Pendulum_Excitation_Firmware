#include "diag_scheduler.h"

#include <stddef.h>

void diag_scheduler_init(diag_scheduler_t *scheduler,
                         uint64_t first_slot_us,
                         uint32_t period_us)
{
    if (scheduler == NULL)
    {
        return;
    }

    scheduler->next_slot_us = first_slot_us;
    scheduler->schedule_index = 0U;
    scheduler->period_us = period_us;
}

diag_schedule_result_t diag_scheduler_take(diag_scheduler_t *scheduler,
                                           uint64_t now_us,
                                           uint64_t *scheduled_time_us,
                                           uint32_t *schedule_index)
{
    uint64_t lateness_us;

    if (scheduler == NULL ||
        scheduled_time_us == NULL ||
        schedule_index == NULL ||
        scheduler->period_us == 0U ||
        now_us < scheduler->next_slot_us)
    {
        return DIAG_SCHEDULE_WAIT;
    }

    *scheduled_time_us = scheduler->next_slot_us;
    *schedule_index = scheduler->schedule_index++;
    lateness_us = now_us - scheduler->next_slot_us;
    scheduler->next_slot_us += scheduler->period_us;
    return lateness_us >= scheduler->period_us
               ? DIAG_SCHEDULE_MISSED
               : DIAG_SCHEDULE_READ;
}
