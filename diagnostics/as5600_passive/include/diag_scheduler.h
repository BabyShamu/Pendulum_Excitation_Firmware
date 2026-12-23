#ifndef DIAG_SCHEDULER_H
#define DIAG_SCHEDULER_H

#include <stdint.h>

#define DIAG_NOMINAL_PERIOD_US 5000U

typedef enum
{
    DIAG_SCHEDULE_WAIT = 0,
    DIAG_SCHEDULE_READ = 1,
    DIAG_SCHEDULE_MISSED = 2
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
                                           uint32_t *schedule_index);

#endif
