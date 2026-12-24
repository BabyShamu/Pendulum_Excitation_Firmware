#include "actuator_compensation.h"

#include <float.h>
#include <math.h>
#include <stddef.h>

#if FLT_RADIX != 2 || FLT_MANT_DIG != 24 || FLT_MAX_EXP != 128
#error "The compensation requires binary32 float precision"
#endif
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__ > 0)
#error "The compensation requires nonfinite-input checks and strict floating point"
#endif
_Static_assert(sizeof(float) == 4U, "The compensation requires 4-byte floats");

actuator_compensation_status_t actuator_compensation_evaluate(
    const actuator_compensation_input_t *input,
    actuator_compensation_output_t *output)
{
    static const float harmonics[ACTUATOR_COMPENSATION_HARMONICS] =
        {1.0f, 3.0f, 5.0f, 7.0f, 9.0f};
    actuator_compensation_output_t computed;
    size_t i;

    if (output == NULL)
    {
        return ACTUATOR_COMPENSATION_INVALID_ARGUMENT;
    }
    for (i = 0U; i < ACTUATOR_COMPENSATION_HARMONICS; ++i)
    {
        output->coefficients_m[i].real_m = 0.0f;
        output->coefficients_m[i].imag_m = 0.0f;
    }
    if (input == NULL)
    {
        return ACTUATOR_COMPENSATION_INVALID_ARGUMENT;
    }
    if (!input->pll_valid)
    {
        return ACTUATOR_COMPENSATION_PLL_INVALID;
    }
    if (!isfinite(input->frequency_rad_s) || input->frequency_rad_s < 2.0f ||
        input->frequency_rad_s > 12.0f)
    {
        return ACTUATOR_COMPENSATION_INVALID_FREQUENCY;
    }
    if (input->mode != 3 && input->mode != 5)
    {
        return ACTUATOR_COMPENSATION_INVALID_MODE;
    }
    if (!isfinite(input->stroke_mm) || input->stroke_mm <= 1e-6f ||
        input->stroke_mm > 30.0f)
    {
        return ACTUATOR_COMPENSATION_INVALID_STROKE;
    }
    if (!input->coefficients_available)
    {
        return ACTUATOR_COMPENSATION_COEFFICIENTS_UNAVAILABLE;
    }
    if (!isfinite(input->actuator_tau_s) || input->actuator_tau_s <= 0.0f ||
        !isfinite(input->regularizer_tau_s) || input->regularizer_tau_s <= 0.0f)
    {
        return ACTUATOR_COMPENSATION_INVALID_PARAMETERS;
    }
    for (i = 0U; i < ACTUATOR_COMPENSATION_HARMONICS; ++i)
    {
        float omega;
        float x;
        float y;
        float real_squared;
        float imag_squared;
        float c;
        if (!isfinite(input->coefficients_mm[i]))
        {
            return ACTUATOR_COMPENSATION_INVALID_COEFFICIENTS;
        }
        omega = (2.0f * input->frequency_rad_s) * harmonics[i];
        x = omega * input->actuator_tau_s;
        y = omega * input->regularizer_tau_s;
        real_squared = 1.0f - x * x;
        imag_squared = 2.0f * x;
        c = input->coefficients_mm[i] / 1000.0f;
        computed.coefficients_m[i].real_m =
            c * (real_squared - imag_squared * y);
        computed.coefficients_m[i].imag_m =
            c * (imag_squared + real_squared * y);
        if (!isfinite(computed.coefficients_m[i].real_m) ||
            !isfinite(computed.coefficients_m[i].imag_m))
        {
            return ACTUATOR_COMPENSATION_NUMERICAL_OVERFLOW;
        }
    }
    *output = computed;
    return ACTUATOR_COMPENSATION_OK;
}
