#include "fourier_command.h"

#include <float.h>
#include <math.h>
#include <stddef.h>

#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__)
#error "fourier_command requires finite-value checks"
#endif

#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "fourier_command requires binary32 double"
#endif

fourier_command_status_t fourier_command_evaluate(
    const fourier_command_input_t *input,
    fourier_command_output_t *output)
{
    double ramp;
    double sum = 0.0;
    double raw;
    unsigned int i;

    if (output == NULL)
    {
        return FOURIER_COMMAND_INVALID_ARGUMENT;
    }
    output->raw_m = 0.0;
    output->ramp = 0.0;
    if (input == NULL)
    {
        return FOURIER_COMMAND_INVALID_ARGUMENT;
    }
    if (input->mode != 3 && input->mode != 5)
    {
        return FOURIER_COMMAND_INVALID_MODE;
    }
    if (!isfinite(input->stroke_mm))
    {
        return FOURIER_COMMAND_INVALID_INPUT;
    }
    if (input->stroke_mm <= 1e-6)
    {
        return FOURIER_COMMAND_DISABLED_STROKE;
    }
    if (!input->pll_valid)
    {
        return FOURIER_COMMAND_PLL_INVALID;
    }
    if (!isfinite(input->amplitude_rad) || !isfinite(input->phase_rad) ||
        !isfinite(input->frequency_rad_s) || !isfinite(input->elapsed_s) ||
        input->amplitude_rad < 0.0 || input->frequency_rad_s < 2.0 ||
        input->frequency_rad_s > 12.0)
    {
        return FOURIER_COMMAND_INVALID_ESTIMATE;
    }
    if (!input->coefficients_available || !input->gain_available)
    {
        return FOURIER_COMMAND_INPUT_UNAVAILABLE;
    }
    if (!isfinite(input->excitation_gain) || !isfinite(input->ramp_time_s) ||
        input->ramp_time_s <= 0.0)
    {
        return FOURIER_COMMAND_INVALID_INPUT;
    }
    for (i = 0; i < FOURIER_COMMAND_HARMONICS; ++i)
    {
        if (!isfinite(input->real_m[i]) || !isfinite(input->imag_m[i]))
        {
            return FOURIER_COMMAND_INVALID_INPUT;
        }
    }

    ramp = input->elapsed_s / input->ramp_time_s;
    ramp = fmin(1.0, fmax(0.0, ramp));
    ramp = ramp * ramp * ramp * (10.0 - 15.0 * ramp + 6.0 * (ramp * ramp));
    for (i = 0; i < FOURIER_COMMAND_HARMONICS; ++i)
    {
        const double angle = (2.0 * input->phase_rad) * (double)(2U * i + 1U);
        if (!isfinite(angle))
        {
            return FOURIER_COMMAND_NUMERICAL_OVERFLOW;
        }
        sum += input->real_m[i] * sin(angle) + input->imag_m[i] * cos(angle);
    }
    raw = -input->excitation_gain * ramp * sum;
    if (!isfinite(ramp) || !isfinite(sum) || !isfinite(raw))
    {
        return FOURIER_COMMAND_NUMERICAL_OVERFLOW;
    }
    output->raw_m = raw;
    output->ramp = ramp;
    return FOURIER_COMMAND_OK;
}
