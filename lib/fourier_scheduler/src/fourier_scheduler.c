#include "fourier_scheduler.h"
#include "fourier_scheduler_tables.h"

#include <float.h>
#include <math.h>
#include <stddef.h>

#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "The scheduler requires binary64 double precision"
#endif
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__ > 0)
#error "The scheduler requires nonfinite-input checks and strict floating point"
#endif
_Static_assert(sizeof(double) == 8U, "The scheduler requires 8-byte doubles");

fourier_scheduler_status_t fourier_scheduler_evaluate(
    double amplitude_rad,
    bool amplitude_available,
    double stroke_mm,
    int mode,
    fourier_scheduler_output_t *output)
{
    const double *table;
    double amplitude;
    double f;
    double g;
    size_t i = 0U;
    size_t k = 0U;
    size_t j;
    size_t h;

    if (output == NULL)
    {
        return FOURIER_SCHEDULER_INVALID_OUTPUT;
    }
    for (h = 0U; h < 5U; ++h)
    {
        output->coefficients_mm[h] = 0.0;
    }
    output->amplitude_clamped = false;
    if (!amplitude_available)
    {
        return FOURIER_SCHEDULER_AMPLITUDE_UNAVAILABLE;
    }
    if (!isfinite(amplitude_rad) || amplitude_rad < 0.0)
    {
        return FOURIER_SCHEDULER_INVALID_AMPLITUDE;
    }
    if (!isfinite(stroke_mm) || stroke_mm < 0.0 || stroke_mm > 30.0)
    {
        return FOURIER_SCHEDULER_INVALID_STROKE;
    }
    if (stroke_mm <= 1e-6)
    {
        return FOURIER_SCHEDULER_ZERO_STROKE;
    }
    if (mode != 3 && mode != 5)
    {
        return FOURIER_SCHEDULER_INVALID_MODE;
    }
    table = mode == 3 ? fourier_lp3 : fourier_lp5;
    amplitude = amplitude_rad;
    if (amplitude < fourier_amplitudes[0])
    {
        amplitude = fourier_amplitudes[0];
    }
    if (amplitude > fourier_amplitudes[FOURIER_AMPLITUDE_COUNT - 1U])
    {
        amplitude = fourier_amplitudes[FOURIER_AMPLITUDE_COUNT - 1U];
    }
    output->amplitude_clamped = amplitude != amplitude_rad;
    for (j = 0U; j < FOURIER_AMPLITUDE_COUNT - 1U; ++j)
    {
        if (amplitude >= fourier_amplitudes[j])
        {
            i = j;
        }
    }
    for (j = 0U; j < FOURIER_STROKE_COUNT - 1U; ++j)
    {
        if (stroke_mm >= fourier_strokes[j])
        {
            k = j;
        }
    }
    f = (amplitude - fourier_amplitudes[i]) /
        (fourier_amplitudes[i + 1U] - fourier_amplitudes[i]);
    g = (stroke_mm - fourier_strokes[k]) /
        (fourier_strokes[k + 1U] - fourier_strokes[k]);
    for (h = 0U; h < (size_t)mode; ++h)
    {
        const size_t base = h * FOURIER_AMPLITUDE_COUNT * FOURIER_STROKE_COUNT +
                            k * FOURIER_AMPLITUDE_COUNT + i;
        output->coefficients_mm[h] =
            (1.0 - f) * ((1.0 - g) * table[base] +
                         g * table[base + FOURIER_AMPLITUDE_COUNT]) +
            f * ((1.0 - g) * table[base + 1U] +
                 g * table[base + FOURIER_AMPLITUDE_COUNT + 1U]);
    }
    return output->amplitude_clamped ? FOURIER_SCHEDULER_AMPLITUDE_CLAMPED
                                     : FOURIER_SCHEDULER_OK;
}
