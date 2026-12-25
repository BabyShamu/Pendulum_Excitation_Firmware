#ifndef AF_VIRTUAL_METRICS_H
#define AF_VIRTUAL_METRICS_H

#include <stdint.h>

typedef struct
{
    uint32_t samples;
    uint32_t previous_us;
    uint8_t have_previous;
    uint8_t have_velocity;
    float previous_raw;
    float previous_velocity;
    float previous_steps;
    float previous_step_velocity;
    float peak_raw_velocity;
    float peak_raw_acceleration;
    float peak_step_velocity;
    float peak_step_acceleration;
    float peak_velocity;
    float peak_acceleration;
    float peak_displacement[3];
    float squared_error[3];
    float max_error[3];
    float signal_sum[3];
    float basis_cos[5], basis_sin[5];
    float cosine[3][5], sine[3][5];
} af_virtual_metrics_t;

typedef struct
{
    float rms_error[3], max_error[3];
    float lag_deg[2], distortion[3];
    uint8_t spectral_valid;
} af_virtual_metrics_result_t;

void af_virtual_metrics_reset(af_virtual_metrics_t *metrics);
int af_virtual_metrics_add(af_virtual_metrics_t *metrics, uint32_t time_us,
                           float phase_rad, float raw_mm, float continuous_mm,
                           float steps_mm, float velocity_mm_s, float acceleration_mm_s2);
int af_virtual_metrics_result(const af_virtual_metrics_t *metrics,
                              af_virtual_metrics_result_t *result);

#endif
