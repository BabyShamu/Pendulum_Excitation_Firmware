#include "excitation_scaling.h"

#include <float.h>
#include <math.h>
#include <stddef.h>

#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "Excitation scaling requires binary32 double precision"
#endif
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__ > 0)
#error "Excitation scaling requires nonfinite-input checks and strict floating point"
#endif
_Static_assert(sizeof(double) == 8U, "Excitation scaling requires 4-byte floats");

excitation_scaling_status_t excitation_scaling_evaluate(
    const excitation_scaling_input_t *input,
    excitation_scaling_output_t *output)
{
    static const double n[EXCITATION_SCALING_HARMONICS] =
        {1.0, 3.0, 5.0, 7.0, 9.0};
    const double pi = 3.14159265358979323846;
    double c[EXCITATION_SCALING_HARMONICS];
    double om[EXCITATION_SCALING_HARMONICS];
    double h[EXCITATION_SCALING_HARMONICS];
    double correction[EXCITATION_SCALING_CONSTRAINTS] = {0.0, 0.0, 0.0, 0.0};
    excitation_scaling_output_t result = {0.0, {0.0}, {0.0}};
    double step;
    double e;
    size_t i;
    size_t k;
    unsigned int j;

    if (output == NULL)
    {
        return EXCITATION_SCALING_INVALID_ARGUMENT;
    }
    *output = result;
    if (input == NULL)
    {
        return EXCITATION_SCALING_INVALID_ARGUMENT;
    }
    if (!input->pll_valid)
    {
        return EXCITATION_SCALING_PLL_INVALID;
    }
    if (!isfinite(input->frequency_rad_s) || input->frequency_rad_s < 2.0 ||
        input->frequency_rad_s > 12.0)
    {
        return EXCITATION_SCALING_INVALID_FREQUENCY;
    }
    if (input->mode != 3 && input->mode != 5)
    {
        return EXCITATION_SCALING_INVALID_MODE;
    }
    if (!isfinite(input->stroke_mm) || input->stroke_mm <= 1e-6 ||
        input->stroke_mm > 30.0)
    {
        return EXCITATION_SCALING_INVALID_STROKE;
    }
    if (!input->coefficients_available)
    {
        return EXCITATION_SCALING_COEFFICIENTS_UNAVAILABLE;
    }
    if (!input->compensation_available)
    {
        return EXCITATION_SCALING_COMPENSATION_UNAVAILABLE;
    }
    if (!isfinite(input->pulley_radius_mm) || input->pulley_radius_mm <= 0.0 ||
        !isfinite(input->motor_speed_limit_rad_s) || input->motor_speed_limit_rad_s <= 0.0 ||
        !isfinite(input->motor_acceleration_limit_rad_s2) ||
        input->motor_acceleration_limit_rad_s2 <= 0.0 ||
        !isfinite(input->actuator_tau_s) || input->actuator_tau_s <= 0.0 ||
        !isfinite(input->regularizer_tau_s) || input->regularizer_tau_s <= 0.0 ||
        !isfinite(input->margin) || input->margin <= 0.0 || input->margin > 1.0)
    {
        return EXCITATION_SCALING_INVALID_PARAMETERS;
    }
    for (i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i)
    {
        double x;
        double y;
        double real_squared;
        double imag_squared;
        if (!isfinite(input->coefficients_mm[i]))
        {
            return EXCITATION_SCALING_INVALID_COEFFICIENTS;
        }
        if (!isfinite(input->compensated_real_m[i]) ||
            !isfinite(input->compensated_imag_m[i]))
        {
            return EXCITATION_SCALING_INVALID_COMPENSATION;
        }
        c[i] = input->coefficients_mm[i] / 1000.0;
        om[i] = (2.0 * input->frequency_rad_s) * n[i];
        x = om[i] * input->actuator_tau_s;
        y = om[i] * input->regularizer_tau_s;
        real_squared = 1.0 - x * x;
        imag_squared = 2.0 * x;
        h[i] = hypot(real_squared - imag_squared * y,
                      imag_squared + real_squared * y);
        if (!isfinite(h[i]))
        {
            return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
        }
    }
    step = (2.0 * pi) / 256.0;
    e = (step * step) / 8.0;
    for (j = 0U; j <= 128U; ++j)
    {
        const double p = (((double)j * 2.0) * pi) / 256.0;
        double sums[EXCITATION_SCALING_CONSTRAINTS] = {0.0, 0.0, 0.0, 0.0};
        for (i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i)
        {
            const double sn = sin(p * n[i]);
            const double cn = cos(p * n[i]);
            sums[0] += sn * c[i];
            sums[1] += (cn * om[i]) * c[i];
            sums[2] += sn * input->compensated_real_m[i] +
                       cn * input->compensated_imag_m[i];
            sums[3] += (sn * (om[i] * om[i])) * c[i];
        }
        for (k = 0U; k < EXCITATION_SCALING_CONSTRAINTS; ++k)
        {
            const double value = fabs(sums[k]);
            if (!isfinite(value))
            {
                return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
            }
            if (value > result.bounds[k])
            {
                result.bounds[k] = value;
            }
        }
    }
    for (i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i)
    {
        const double n2 = n[i] * n[i];
        correction[0] += fabs(n2 * c[i]);
        correction[1] += fabs((n2 * om[i]) * c[i]);
        correction[2] += fabs((n2 * h[i]) * c[i]);
        correction[3] += fabs((n2 * (om[i] * om[i])) * c[i]);
    }
    result.limits[0] = input->stroke_mm / 1000.0;
    result.limits[1] = (input->pulley_radius_mm / 1000.0) *
                       input->motor_speed_limit_rad_s;
    result.limits[2] = result.limits[0] - 1e-9;
    result.limits[3] = (input->motor_acceleration_limit_rad_s2 *
                        input->pulley_radius_mm) / 1000.0;
    result.gain = 1.0;
    for (k = 0U; k < EXCITATION_SCALING_CONSTRAINTS; ++k)
    {
        result.bounds[k] += e * correction[k];
        if (!isfinite(result.bounds[k]) || !isfinite(result.limits[k]))
        {
            return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
        }
        if (result.bounds[k] > 0.0)
        {
            const double candidate = (input->margin * result.limits[k]) / result.bounds[k];
            if (candidate < result.gain)
            {
                result.gain = candidate;
            }
        }
    }
    if (!isfinite(result.gain))
    {
        return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
    }
    *output = result;
    return EXCITATION_SCALING_OK;
}
