#ifndef STAGE8B_OFFLINE_PIPELINE_H
#define STAGE8B_OFFLINE_PIPELINE_H

#include <stddef.h>
#include "adaptive_pll.h"
#include "amplitude_regulator.h"
#include "low_amplitude_protection.h"
#include "predictive_governor.h"

typedef struct {
    adaptive_pll_state_t pll;
    amplitude_regulator_state_t regulator;
    predictive_governor_state_t governor;
    low_amplitude_state_t protection;
} offline_state_t;

typedef struct {
    double time_s, theta_rad, target_deg, stroke_mm;
    int mode, regulator_enabled, protection_enabled, reset;
} offline_input_t;

typedef struct {
    double phase, frequency, valid, amplitude, elapsed;
    double coefficients[5], clamped, real[5], imag[5];
    double scaling, error, requested, rho, combined, raw, ramp;
    double command, lambda, peak_stroke, peak_speed, peak_accel, fallback;
    double stop, dwell;
    int scheduler_status, compensation_status, scaling_status, waveform_status;
    int regulator_status, governor_status, protection_status;
} offline_output_t;

int offline_reset(offline_state_t *state);
int offline_step(offline_state_t *state, const offline_input_t *input, offline_output_t *output);
size_t offline_state_size(void);

#endif
