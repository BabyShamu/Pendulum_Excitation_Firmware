#ifndef DIAG_SENSOR_H
#define DIAG_SENSOR_H

#include "diag_protocol.h"

#include <stdbool.h>
#include <stdint.h>

#define DIAG_AS5600_COUNTS_PER_REVOLUTION 4096U
#define DIAG_AS5600_MAX_STEP_COUNTS 512U
#define DIAG_MICRODEGREES_PER_DEGREE 1000000LL

typedef struct
{
    uint16_t zero_raw_count;
    uint16_t previous_accepted_raw;
    bool zero_valid;
    bool previous_accepted_valid;
    bool zero_capture_pending;
} diag_sensor_state_t;

typedef struct
{
    uint16_t raw_count;
    bool raw_available;
    bool measurement_valid;
    int32_t angle_microdegrees;
    diag_classification_t classification;
} diag_measurement_result_t;

bool diag_angle_microdegrees(uint16_t raw_count,
                             uint16_t zero_count,
                             bool zero_valid,
                             int32_t *angle_microdegrees);
bool diag_angle_step_is_plausible(uint16_t raw_count,
                                  uint16_t previous_raw_count);
diag_measurement_result_t diag_process_measurement(diag_sensor_state_t *state,
                                                   bool read_succeeded,
                                                   bool read_timed_out,
                                                   uint16_t raw_count);

#endif
