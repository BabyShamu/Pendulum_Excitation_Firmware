#include "actuator_compensation.h"

#include <float.h>
#include <math.h>
#include <stddef.h>

#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "The compensation requires binary32 double precision"
#endif
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__ > 0)
#error "The compensation requires nonfinite-input checks and strict floating point"
#endif
_Static_assert(sizeof(double) == 8U, "The compensation requires 4-byte floats");

actuator_compensation_status_t actuator_compensation_evaluate(
    const actuator_compensation_input_t *input,
    actuator_compensation_output_t *output)
{
    static const double harmonics[ACTUATOR_COMPENSATION_HARMONICS] =
        {1.0, 3.0, 5.0, 7.0, 9.0};
    actuator_compensation_output_t computed;
    size_t i;

    if (output == NULL)
    {
        return ACTUATOR_COMPENSATION_INVALID_ARGUMENT;
    }
    for (i = 0U; i < ACTUATOR_COMPENSATION_HARMONICS; ++i)
    {
        output->coefficients_m[i].real_m = 0.0;
        output->coefficients_m[i].imag_m = 0.0;
    }
    if (input == NULL)
    {
        return ACTUATOR_COMPENSATION_INVALID_ARGUMENT;
    }
    if (!input->pll_valid)
    {
        return ACTUATOR_COMPENSATION_PLL_INVALID;
    }
    if (!isfinite(input->frequency_rad_s) || input->frequency_rad_s < 2.0 ||
        input->frequency_rad_s > 12.0)
    {
        return ACTUATOR_COMPENSATION_INVALID_FREQUENCY;
    }
    if (input->mode != 3 && input->mode != 5)
    {
        return ACTUATOR_COMPENSATION_INVALID_MODE;
    }
    if (!isfinite(input->stroke_mm) || input->stroke_mm <= 1e-6 ||
        input->stroke_mm > 30.0)
    {
        return ACTUATOR_COMPENSATION_INVALID_STROKE;
    }
    if (!input->coefficients_available)
    {
        return ACTUATOR_COMPENSATION_COEFFICIENTS_UNAVAILABLE;
    }
    if (!isfinite(input->actuator_tau_s) || input->actuator_tau_s <= 0.0 ||
        !isfinite(input->regularizer_tau_s) || input->regularizer_tau_s <= 0.0)
    {
        return ACTUATOR_COMPENSATION_INVALID_PARAMETERS;
    }
    for (i = 0U; i < ACTUATOR_COMPENSATION_HARMONICS; ++i)
    {
        double omega;
        double x;
        double y;
        double real_squared;
        double imag_squared;
        double c;
        if (!isfinite(input->coefficients_mm[i]))
        {
            return ACTUATOR_COMPENSATION_INVALID_COEFFICIENTS;
        }
        omega = (2.0 * input->frequency_rad_s) * harmonics[i];
        x = omega * input->actuator_tau_s;
        y = omega * input->regularizer_tau_s;
        real_squared = 1.0 - x * x;
        imag_squared = 2.0 * x;
        c = input->coefficients_mm[i] / 1000.0;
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
