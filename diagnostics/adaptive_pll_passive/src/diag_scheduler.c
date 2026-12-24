#include "diag_scheduler.h"

#include <limits.h>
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
                                           uint32_t *schedule_index,
                                           uint32_t *lateness_us)
{
    uint64_t lateness;
    diag_schedule_result_t result;

    if (scheduler == NULL || scheduled_time_us == NULL ||
        schedule_index == NULL || lateness_us == NULL ||
        scheduler->period_us == 0U)
    {
        return DIAG_SCHEDULE_OVERFLOW;
    }
    if (now_us < scheduler->next_slot_us)
    {
        return DIAG_SCHEDULE_WAIT;
    }
    *scheduled_time_us = scheduler->next_slot_us;
    *schedule_index = scheduler->schedule_index++;
    lateness = now_us - scheduler->next_slot_us;
    *lateness_us = lateness > UINT32_MAX ? UINT32_MAX : (uint32_t)lateness;
    result = lateness >= scheduler->period_us
                 ? DIAG_SCHEDULE_MISSED
                 : DIAG_SCHEDULE_READ;
    if (scheduler->next_slot_us > UINT64_MAX - scheduler->period_us)
    {
        scheduler->period_us = 0U;
        return DIAG_SCHEDULE_OVERFLOW;
    }
    scheduler->next_slot_us += scheduler->period_us;
    return result;
}

bool diag_scheduler_can_report(const diag_scheduler_t *scheduler,
                               diag_schedule_result_t serviced,
                               uint64_t now_us,
                               uint64_t report_due_us,
                               uint32_t minimum_slack_us)
{
    return scheduler != NULL && scheduler->period_us != 0U &&
           (serviced == DIAG_SCHEDULE_READ ||
            serviced == DIAG_SCHEDULE_MISSED) &&
           now_us >= report_due_us && now_us < scheduler->next_slot_us &&
           scheduler->next_slot_us - now_us >= minimum_slack_us;
}