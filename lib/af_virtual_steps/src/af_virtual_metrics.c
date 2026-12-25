#include "af_virtual_metrics.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

void af_virtual_metrics_reset(af_virtual_metrics_t *metrics)
{
    if (metrics != NULL)
        memset(metrics, 0, sizeof(*metrics));
}

int af_virtual_metrics_add(af_virtual_metrics_t *m, uint32_t time_us,
                           float phase_rad, float raw_mm, float continuous_mm,
                           float steps_mm, float velocity_mm_s, float acceleration_mm_s2)
{
    float values[3] = {raw_mm, continuous_mm, steps_mm};
    float c, s, ck, sk;
    uint32_t k, j;
    if (m == NULL || !isfinite(phase_rad) || !isfinite(raw_mm) ||
        !isfinite(continuous_mm) || !isfinite(steps_mm) ||
        !isfinite(velocity_mm_s) || !isfinite(acceleration_mm_s2))
        return 1;
    if (m->have_previous != 0U)
    {
        uint32_t dt_us = time_us - m->previous_us;
        float velocity, step_velocity;
        if (dt_us < 4940U || dt_us > 5060U)
            return 2;
        velocity = (raw_mm - m->previous_raw) * (1000000.0f / (float)dt_us);
        step_velocity = (steps_mm - m->previous_steps) * (1000000.0f / (float)dt_us);
        m->peak_raw_velocity = fmaxf(m->peak_raw_velocity, fabsf(velocity));
        m->peak_step_velocity = fmaxf(m->peak_step_velocity, fabsf(step_velocity));
        if (m->have_velocity != 0U)
        {
            m->peak_raw_acceleration = fmaxf(
                m->peak_raw_acceleration,
                fabsf(velocity - m->previous_velocity) * (1000000.0f / (float)dt_us));
            m->peak_step_acceleration = fmaxf(
                m->peak_step_acceleration,
                fabsf(step_velocity - m->previous_step_velocity) * (1000000.0f / (float)dt_us));
        }
        m->previous_velocity = velocity;
        m->previous_step_velocity = step_velocity;
        m->have_velocity = 1U;
    }
    m->previous_raw = raw_mm;
    m->previous_steps = steps_mm;
    m->previous_us = time_us;
    m->have_previous = 1U;
    m->peak_velocity = fmaxf(m->peak_velocity, fabsf(velocity_mm_s));
    m->peak_acceleration = fmaxf(m->peak_acceleration, fabsf(acceleration_mm_s2));
    for (j = 0U; j < 2U; j++)
    {
        float error = values[j + 1U] - raw_mm;
        m->squared_error[j] += error * error;
        m->max_error[j] = fmaxf(m->max_error[j], fabsf(error));
    }
    {
        float error = steps_mm - continuous_mm;
        m->squared_error[2] += error * error;
        m->max_error[2] = fmaxf(m->max_error[2], fabsf(error));
    }
    c = cosf(phase_rad);
    s = sinf(phase_rad);
    ck = c;
    sk = s;
    for (k = 0U; k < 5U; k++)
    {
        float next = ck * c - sk * s;
        m->basis_cos[k] += ck;
        m->basis_sin[k] += sk;
        for (j = 0U; j < 3U; j++)
        {
            m->cosine[j][k] += values[j] * ck;
            m->sine[j][k] += values[j] * sk;
        }
        sk = sk * c + ck * s;
        ck = next;
    }
    for (j = 0U; j < 3U; j++)
    {
        m->signal_sum[j] += values[j];
        m->peak_displacement[j] = fmaxf(m->peak_displacement[j], fabsf(values[j]));
    }
    m->samples++;
    return 0;
}

int af_virtual_metrics_result(const af_virtual_metrics_t *m,
                              af_virtual_metrics_result_t *result)
{
    float fundamental[3], angle[3];
    uint32_t j, k;
    if (m == NULL || result == NULL || m->samples == 0U)
        return 1;
    memset(result, 0, sizeof(*result));
    for (j = 0U; j < 3U; j++)
    {
        result->rms_error[j] = sqrtf(m->squared_error[j] / (float)m->samples);
        result->max_error[j] = m->max_error[j];
    }
    for (j = 0U; j < 3U; j++)
    {
        float harmonic_power = 0.0f;
        float mean = m->signal_sum[j] / (float)m->samples;
        for (k = 0U; k < 5U; k++)
        {
            float real = m->cosine[j][k] - mean * m->basis_cos[k];
            float imag = m->sine[j][k] - mean * m->basis_sin[k];
            float power = real * real + imag * imag;
            if (k == 0U)
            {
                fundamental[j] = power;
                angle[j] = atan2f(-imag, real);
            }
            else
                harmonic_power += power;
        }
        if (fundamental[j] <= 0.000001f)
            return 0;
        result->distortion[j] = sqrtf(harmonic_power / fundamental[j]);
    }
    for (j = 0U; j < 2U; j++)
    {
        float lag = angle[0] - angle[j + 1U];
        if (lag > 3.14159265358979323846f)
            lag -= 6.28318530717958647692f;
        else if (lag < -3.14159265358979323846f)
            lag += 6.28318530717958647692f;
        result->lag_deg[j] = lag * (180.0f / 3.14159265358979323846f);
    }
    result->spectral_valid = 1U;
    return 0;
}
