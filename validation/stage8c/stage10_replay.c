#include "practical_adaptive_fourier.h"

#include <stdint.h>

/* Host-only bridge: there is deliberately no GPIO or motion authorization. */
static practical_af_state_t controller;

int stage10_replay_start(void)
{
    practical_af_config_t config;
    if (practical_af_init(&controller) != 0)
        return 1;
    config = controller.config;
    config.duration_ms = 60000U;
    if (practical_af_set_config(&controller, &config) != 0)
        return 2;
    return practical_af_start(&controller, 0U);
}

int stage10_replay_sample(uint64_t actual_us, uint32_t index, float theta,
                          float *raw_mm, int *lifecycle)
{
    practical_af_sample_t sample = {0};
    practical_af_output_t output;
    if (raw_mm == 0 || lifecycle == 0)
        return 1;
    sample.theta_rad = theta;
    sample.theta_valid = true;
    sample.sensor_read_succeeded = true;
    sample.measurement_fresh = true;
    sample.zero_reference_valid = true;
    sample.timing_accepted = true;
    sample.measured_time_us = actual_us;
    sample.scheduled_time_us = 5000U + (uint64_t)index * 5000U;
    sample.schedule_index = index;
    sample.attempt_index = index;
    sample.now_ms = (uint32_t)(actual_us / 1000U);
    output = practical_af_step(&controller, &sample);
    if (output.motion_authorized || output.motion_authorized_m != 0.0f ||
        controller.motion_authorized)
        return 2;
    if (output.lifecycle == PRACTICAL_AF_FAULTED)
        return 3;
    if (output.lifecycle == PRACTICAL_AF_READY &&
        practical_af_arm_shadow(&controller, sample.now_ms) != 0)
        return 4;
    *raw_mm = output.lifecycle == PRACTICAL_AF_ARMED_SHADOW ?
        output.raw_fourier_m * 1000.0f : 0.0f;
    *lifecycle = (int)output.lifecycle;
    return 0;
}
