#include "diag_sensor.h"

#include <stddef.h>

bool diag_angle_microdegrees(uint16_t raw_count,
                             uint16_t zero_count,
                             bool zero_valid,
                             int32_t *angle_microdegrees)
{
    int32_t relative_counts;
    int64_t numerator;
    int64_t rounded;

    if (!zero_valid ||
        angle_microdegrees == NULL ||
        raw_count >= DIAG_AS5600_COUNTS_PER_REVOLUTION ||
        zero_count >= DIAG_AS5600_COUNTS_PER_REVOLUTION)
    {
        return false;
    }

    relative_counts = (int32_t)raw_count - (int32_t)zero_count;
    if (relative_counts > 2048)
    {
        relative_counts -= (int32_t)DIAG_AS5600_COUNTS_PER_REVOLUTION;
    }
    else if (relative_counts < -2048)
    {
        relative_counts += (int32_t)DIAG_AS5600_COUNTS_PER_REVOLUTION;
    }

    numerator = (int64_t)relative_counts * 360LL *
                DIAG_MICRODEGREES_PER_DEGREE;
    rounded = numerator >= 0
                  ? (numerator + 2048LL) / 4096LL
                  : (numerator - 2048LL) / 4096LL;
    *angle_microdegrees = (int32_t)rounded;
    return true;
}

bool diag_angle_step_is_plausible(uint16_t raw_count,
                                  uint16_t previous_raw_count)
{
    int32_t difference;

    if (raw_count >= DIAG_AS5600_COUNTS_PER_REVOLUTION ||
        previous_raw_count >= DIAG_AS5600_COUNTS_PER_REVOLUTION)
    {
        return false;
    }

    difference = (int32_t)raw_count - (int32_t)previous_raw_count;
    if (difference > 2048)
    {
        difference -= (int32_t)DIAG_AS5600_COUNTS_PER_REVOLUTION;
    }
    else if (difference < -2048)
    {
        difference += (int32_t)DIAG_AS5600_COUNTS_PER_REVOLUTION;
    }

    if (difference < 0)
    {
        difference = -difference;
    }
    return difference <= (int32_t)DIAG_AS5600_MAX_STEP_COUNTS;
}

diag_measurement_result_t diag_process_measurement(diag_sensor_state_t *state,
                                                   bool read_succeeded,
                                                   bool read_timed_out,
                                                   uint16_t raw_count)
{
    diag_measurement_result_t result = {
        .raw_count = DIAG_RAW_COUNT_MISSING,
        .raw_available = false,
        .measurement_valid = false,
        .angle_microdegrees = DIAG_ANGLE_MISSING,
        .classification = DIAG_CLASS_I2C_ERROR,
    };

    if (state == NULL)
    {
        return result;
    }
    if (!read_succeeded)
    {
        result.classification = read_timed_out
                                    ? DIAG_CLASS_I2C_TIMEOUT
                                    : DIAG_CLASS_I2C_ERROR;
        return result;
    }

    result.raw_count = raw_count;
    result.raw_available = true;
    if (raw_count >= DIAG_AS5600_COUNTS_PER_REVOLUTION)
    {
        result.classification = DIAG_CLASS_RAW_INVALID;
        return result;
    }
    if (state->previous_accepted_valid &&
        !diag_angle_step_is_plausible(raw_count, state->previous_accepted_raw))
    {
        result.classification = DIAG_CLASS_PLAUSIBILITY_REJECTED;
        return result;
    }

    state->previous_accepted_raw = raw_count;
    state->previous_accepted_valid = true;
    if (state->zero_capture_pending)
    {
        state->zero_raw_count = raw_count;
        state->zero_valid = true;
        state->zero_capture_pending = false;
        result.classification = DIAG_CLASS_ZERO_CAPTURED;
        result.measurement_valid = true;
        result.angle_microdegrees = 0;
        return result;
    }

    if (!diag_angle_microdegrees(raw_count,
                                 state->zero_raw_count,
                                 state->zero_valid,
                                 &result.angle_microdegrees))
    {
        result.classification = DIAG_CLASS_ZERO_INVALID;
        return result;
    }

    result.classification = DIAG_CLASS_OK;
    result.measurement_valid = true;
    return result;
}
