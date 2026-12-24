#include "predictive_governor.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

/* Diagnostic only: this does not evaluate or enforce actuator constraints. */
predictive_governor_status_t v4_diagnostic_bypass_init(predictive_governor_state_t *state)
{
    if (state == NULL) return PREDICTIVE_GOVERNOR_INVALID_ARGUMENT;
    memset(state, 0, sizeof(*state));
    return PREDICTIVE_GOVERNOR_OK;
}

predictive_governor_status_t v4_diagnostic_bypass_step(
    predictive_governor_state_t *state, const predictive_governor_input_t *input,
    predictive_governor_output_t *output)
{
    if (state == NULL || input == NULL || output == NULL)
        return PREDICTIVE_GOVERNOR_INVALID_ARGUMENT;
    memset(output, 0, sizeof(*output));
    if (!input->raw_available) return PREDICTIVE_GOVERNOR_INPUT_UNAVAILABLE;
    if (!isfinite(input->raw_m)) return PREDICTIVE_GOVERNOR_NONFINITE_INPUT;
    output->command_mm = input->raw_m * 1000.0;
    if (!isfinite(output->command_mm)) {
        memset(output, 0, sizeof(*output));
        return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
    }
    output->lambda = NAN;
    output->peak_stroke_mm = NAN;
    output->peak_motor_speed_rad_s = NAN;
    output->peak_acceleration_m_s2 = NAN;
    output->fallback_feasible = false;
    return PREDICTIVE_GOVERNOR_OK;
}
