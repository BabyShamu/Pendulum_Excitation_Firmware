#include "low_amplitude_protection.h"
#include <float.h>
#include <math.h>
#include <stddef.h>
#include <string.h>

#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__)
#error "low_amplitude_protection requires finite-value checks"
#endif
#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "low_amplitude_protection requires binary64"
#endif
_Static_assert(sizeof(double) == 8, "low_amplitude_protection requires 8-byte double");

low_amplitude_status_t low_amplitude_init(low_amplitude_state_t *state)
{
    if (state == NULL) return LOW_AMPLITUDE_INVALID_ARGUMENT;
    memset(state, 0, sizeof(*state));
    return LOW_AMPLITUDE_OK;
}

low_amplitude_status_t low_amplitude_step(low_amplitude_state_t *state,
    const low_amplitude_input_t *input, low_amplitude_output_t *output)
{
    low_amplitude_state_t next;
    low_amplitude_output_t result = {0};
    double required;
    if (output != NULL) memset(output, 0, sizeof(*output));
    if (state == NULL || input == NULL || output == NULL)
        return LOW_AMPLITUDE_INVALID_ARGUMENT;
    next = *state;
    if (!input->enabled) {
        next.low_samples = 0;
        next.tripped = false;
        *state = next;
        *output = result;
        return LOW_AMPLITUDE_OK;
    }
    if (!isfinite(input->threshold_rad) || input->threshold_rad <= 0 ||
        !isfinite(input->confirmation_s) || input->confirmation_s < 0 ||
        !isfinite(input->sample_time_s) || input->sample_time_s <= 0)
        return LOW_AMPLITUDE_REFERENCE_PARAMETER_ASSERT;
    required = ceil(input->confirmation_s / input->sample_time_s) + 1;
    if (!isfinite(required) || !isfinite(next.low_samples))
        return LOW_AMPLITUDE_NUMERICAL_FAILURE;
    if (!next.tripped) {
        if (isfinite(input->theta_rad) && fabs(input->theta_rad) <= input->threshold_rad)
            next.low_samples += 1;
        else
            next.low_samples = 0;
        if (next.low_samples >= required) next.tripped = true;
    }
    result.stop = next.tripped;
    result.low_time_s = fmax(0, (next.low_samples - 1) * input->sample_time_s);
    if (!isfinite(result.low_time_s) || !isfinite(next.low_samples))
        return LOW_AMPLITUDE_NUMERICAL_FAILURE;
    *state = next;
    *output = result;
    return LOW_AMPLITUDE_OK;
}
