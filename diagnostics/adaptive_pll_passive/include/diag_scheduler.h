#ifndef DIAG_SCHEDULER_H
#define DIAG_SCHEDULER_H

#include <stdbool.h>
#include <stdint.h>

typedef enum
{
    DIAG_SCHEDULE_WAIT = 0,
    DIAG_SCHEDULE_READ = 1,
    DIAG_SCHEDULE_MISSED = 2,
    DIAG_SCHEDULE_OVERFLOW = 3
} diag_schedule_result_t;

typedef struct
{
    uint64_t next_slot_us;
    uint32_t schedule_index;
    uint32_t period_us;
} diag_scheduler_t;

void diag_scheduler_init(diag_scheduler_t *scheduler,
                         uint64_t first_slot_us,
                         uint32_t period_us);
diag_schedule_result_t diag_scheduler_take(diag_scheduler_t *scheduler,
                                           uint64_t now_us,
                                           uint64_t *scheduled_time_us,
                                           uint32_t *schedule_index,
                                           uint32_t *lateness_us);
bool diag_scheduler_can_report(const diag_scheduler_t *scheduler,
                               diag_schedule_result_t serviced,
                               uint64_t now_us,
                               uint64_t report_due_us,
                               uint32_t minimum_slack_us);

#endif