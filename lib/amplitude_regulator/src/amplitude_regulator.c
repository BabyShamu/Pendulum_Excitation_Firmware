#include "amplitude_regulator.h"
#include <float.h>
#include <math.h>
#include <stddef.h>
#include <string.h>

#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__)
#error "amplitude_regulator requires finite-value checks"
#endif
#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "amplitude_regulator requires binary64"
#endif
_Static_assert(sizeof(double) == 8, "amplitude_regulator requires 8-byte double");

static double clamp(double x, double lo, double hi)
{
    return fmin(hi, fmax(lo, x));
}

amplitude_regulator_status_t amplitude_regulator_init(amplitude_regulator_state_t *state)
{
    if (state == NULL) return AMPLITUDE_REGULATOR_INVALID_ARGUMENT;
    memset(state, 0, sizeof(*state));
    return AMPLITUDE_REGULATOR_OK;
}

amplitude_regulator_status_t amplitude_regulator_step(amplitude_regulator_state_t *state,
    const amplitude_regulator_input_t *input, amplitude_regulator_output_t *output)
{
    amplitude_regulator_state_t next;
    amplitude_regulator_output_t result = {0};
    double target, unconstrained, delta, max_delta;
    if (output != NULL) memset(output, 0, sizeof(*output));
    if (state == NULL || input == NULL || output == NULL)
        return AMPLITUDE_REGULATOR_INVALID_ARGUMENT;
    next = *state;
    if (!input->enabled) {
        next.integral = 0;
        next.previous_rho = 1;
        result.requested = 1;
        result.rho = 1;
        *state = next;
        *output = result;
        return AMPLITUDE_REGULATOR_OK;
    }
    target = input->target_deg * 0.017453292519943295769236907684886;
    if (!isfinite(target) || target <= 0 ||
        !isfinite(input->kp) || input->kp < 0 ||
        !isfinite(input->ki) || input->ki < 0 ||
        !isfinite(input->rate_limit_per_s) || input->rate_limit_per_s <= 0 ||
        !isfinite(input->sample_time_s) || input->sample_time_s <= 0)
        return AMPLITUDE_REGULATOR_REFERENCE_PARAMETER_ASSERT;
    if (!input->valid || !isfinite(input->amplitude_rad) || input->amplitude_rad < 0) {
        next.integral = 0;
        next.previous_rho = 0;
        *state = next;
        *output = result;
        return AMPLITUDE_REGULATOR_OK;
    }
    if (!isfinite(next.integral) || !isfinite(next.previous_rho))
        return AMPLITUDE_REGULATOR_NUMERICAL_FAILURE;
    result.error_rad = target - input->amplitude_rad;
    if (input->ki == 0) next.integral = 0;
    unconstrained = input->kp * result.error_rad + next.integral;
    result.requested = clamp(unconstrained, 0, 1);
    max_delta = input->rate_limit_per_s * input->sample_time_s;
    delta = clamp(result.requested - next.previous_rho, -max_delta, max_delta);
    result.rho = clamp(next.previous_rho + delta, 0, 1);
    if (input->ki > 0) {
        double di = input->ki * result.error_rad * input->sample_time_s;
        if ((di > 0 && unconstrained < 1 && result.requested <= result.rho + 1e-12) ||
            (di < 0 && unconstrained > 0 && result.requested >= result.rho - 1e-12))
            next.integral += di;
        next.integral = clamp(next.integral, 0, 1);
    }
    next.previous_rho = result.rho;
    if (!isfinite(result.error_rad) || !isfinite(unconstrained) ||
        !isfinite(max_delta) || !isfinite(next.integral) || !isfinite(result.rho))
        return AMPLITUDE_REGULATOR_NUMERICAL_FAILURE;
    *state = next;
    *output = result;
    return AMPLITUDE_REGULATOR_OK;
}
