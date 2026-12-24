#include "excitation_scaling.h"

#include <float.h>
#include <math.h>
#include <stddef.h>

#if FLT_RADIX != 2 || FLT_MANT_DIG != 24 || FLT_MAX_EXP != 128
#error "Excitation scaling requires binary32 float precision"
#endif
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__ > 0)
#error "Excitation scaling requires nonfinite-input checks and strict floating point"
#endif
_Static_assert(sizeof(float) == 4U, "Excitation scaling requires 4-byte floats");

static float v41_sine[129][EXCITATION_SCALING_HARMONICS];
static float v41_cosine[129][EXCITATION_SCALING_HARMONICS];
static bool v41_ready;

int excitation_scaling_lut_init(void)
{
    static const float n[EXCITATION_SCALING_HARMONICS] =
        {1.0f, 3.0f, 5.0f, 7.0f, 9.0f};
    const float pi = 3.14159265358979323846f;

    v41_ready = false;
    for (unsigned int j = 0U; j <= 128U; ++j)
    {
        const float p = (((float)j * 2.0f) * pi) / 256.0f;
        for (size_t i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i)
        {
            v41_sine[j][i] = sinf(p * n[i]);
            v41_cosine[j][i] = cosf(p * n[i]);
            if (!isfinite(v41_sine[j][i]) || !isfinite(v41_cosine[j][i]))
            {
                return 1;
            }
        }
    }
    v41_ready = true;
    return 0;
}

int excitation_scaling_lut_ready(void)
{
    return v41_ready ? 1 : 0;
}

excitation_scaling_status_t excitation_scaling_evaluate(
    const excitation_scaling_input_t *input,
    excitation_scaling_output_t *output)
{
    static const float n[EXCITATION_SCALING_HARMONICS] =
        {1.0f, 3.0f, 5.0f, 7.0f, 9.0f};
    const float pi = 3.14159265358979323846f;
    float c[EXCITATION_SCALING_HARMONICS];
    float om[EXCITATION_SCALING_HARMONICS];
    float h[EXCITATION_SCALING_HARMONICS];
    float correction[EXCITATION_SCALING_CONSTRAINTS] = {0.0f, 0.0f, 0.0f, 0.0f};
    excitation_scaling_output_t result = {0.0f, {0.0f}, {0.0f}};
    float step;
    float e;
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
    if (!v41_ready)
    {
        if (excitation_scaling_lut_init() != 0)
        {
            return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
        }
    }
    if (!input->pll_valid)
    {
        return EXCITATION_SCALING_PLL_INVALID;
    }
    if (!isfinite(input->frequency_rad_s) || input->frequency_rad_s < 2.0f ||
        input->frequency_rad_s > 12.0f)
    {
        return EXCITATION_SCALING_INVALID_FREQUENCY;
    }
    if (input->mode != 3 && input->mode != 5)
    {
        return EXCITATION_SCALING_INVALID_MODE;
    }
    if (!isfinite(input->stroke_mm) || input->stroke_mm <= 1e-6f ||
        input->stroke_mm > 30.0f)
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
    if (!isfinite(input->pulley_radius_mm) || input->pulley_radius_mm <= 0.0f ||
        !isfinite(input->motor_speed_limit_rad_s) || input->motor_speed_limit_rad_s <= 0.0f ||
        !isfinite(input->motor_acceleration_limit_rad_s2) ||
        input->motor_acceleration_limit_rad_s2 <= 0.0f ||
        !isfinite(input->actuator_tau_s) || input->actuator_tau_s <= 0.0f ||
        !isfinite(input->regularizer_tau_s) || input->regularizer_tau_s <= 0.0f ||
        !isfinite(input->margin) || input->margin <= 0.0f || input->margin > 1.0f)
    {
        return EXCITATION_SCALING_INVALID_PARAMETERS;
    }
    for (i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i)
    {
        float x;
        float y;
        float real_squared;
        float imag_squared;
        if (!isfinite(input->coefficients_mm[i]))
        {
            return EXCITATION_SCALING_INVALID_COEFFICIENTS;
        }
        if (!isfinite(input->compensated_real_m[i]) ||
            !isfinite(input->compensated_imag_m[i]))
        {
            return EXCITATION_SCALING_INVALID_COMPENSATION;
        }
        c[i] = input->coefficients_mm[i] / 1000.0f;
        om[i] = (2.0f * input->frequency_rad_s) * n[i];
        x = om[i] * input->actuator_tau_s;
        y = om[i] * input->regularizer_tau_s;
        real_squared = 1.0f - x * x;
        imag_squared = 2.0f * x;
        h[i] = hypotf(real_squared - imag_squared * y,
                      imag_squared + real_squared * y);
        if (!isfinite(h[i]))
        {
            return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
        }
    }
    step = (2.0f * pi) / 256.0f;
    e = (step * step) / 8.0f;
    for (j = 0U; j <= 128U; ++j)
    {
        float sums[EXCITATION_SCALING_CONSTRAINTS] = {0.0f, 0.0f, 0.0f, 0.0f};
        for (i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i)
        {
            const float sn = v41_sine[j][i];
            const float cn = v41_cosine[j][i];
            sums[0] += sn * c[i];
            sums[1] += (cn * om[i]) * c[i];
            sums[2] += sn * input->compensated_real_m[i] +
                       cn * input->compensated_imag_m[i];
            sums[3] += (sn * (om[i] * om[i])) * c[i];
        }
        for (k = 0U; k < EXCITATION_SCALING_CONSTRAINTS; ++k)
        {
            const float value = fabsf(sums[k]);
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
        const float n2 = n[i] * n[i];
        correction[0] += fabsf(n2 * c[i]);
        correction[1] += fabsf((n2 * om[i]) * c[i]);
        correction[2] += fabsf((n2 * h[i]) * c[i]);
        correction[3] += fabsf((n2 * (om[i] * om[i])) * c[i]);
    }
    result.limits[0] = input->stroke_mm / 1000.0f;
    result.limits[1] = (input->pulley_radius_mm / 1000.0f) *
                       input->motor_speed_limit_rad_s;
    result.limits[2] = result.limits[0] - 1e-9f;
    result.limits[3] = (input->motor_acceleration_limit_rad_s2 *
                        input->pulley_radius_mm) / 1000.0f;
    result.gain = 1.0f;
    for (k = 0U; k < EXCITATION_SCALING_CONSTRAINTS; ++k)
    {
        result.bounds[k] += e * correction[k];
        if (!isfinite(result.bounds[k]) || !isfinite(result.limits[k]))
        {
            return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
        }
        if (result.bounds[k] > 0.0f)
        {
            const float candidate = (input->margin * result.limits[k]) / result.bounds[k];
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
