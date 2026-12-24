#ifndef EXCITATION_SCALING_H
#define EXCITATION_SCALING_H

#include <stdbool.h>

#define EXCITATION_SCALING_HARMONICS 5U
#define EXCITATION_SCALING_CONSTRAINTS 4U

typedef enum
{
    EXCITATION_SCALING_OK,
    EXCITATION_SCALING_PLL_INVALID,
    EXCITATION_SCALING_INVALID_FREQUENCY,
    EXCITATION_SCALING_INVALID_MODE,
    EXCITATION_SCALING_INVALID_STROKE,
    EXCITATION_SCALING_COEFFICIENTS_UNAVAILABLE,
    EXCITATION_SCALING_COMPENSATION_UNAVAILABLE,
    EXCITATION_SCALING_INVALID_COEFFICIENTS,
    EXCITATION_SCALING_INVALID_COMPENSATION,
    EXCITATION_SCALING_INVALID_PARAMETERS,
    EXCITATION_SCALING_NUMERICAL_OVERFLOW,
    EXCITATION_SCALING_INVALID_ARGUMENT
} excitation_scaling_status_t;

typedef struct
{
    double coefficients_mm[EXCITATION_SCALING_HARMONICS];
    double compensated_real_m[EXCITATION_SCALING_HARMONICS];
    double compensated_imag_m[EXCITATION_SCALING_HARMONICS];
    double frequency_rad_s;
    double stroke_mm;
    double pulley_radius_mm;
    double motor_speed_limit_rad_s;
    double motor_acceleration_limit_rad_s2;
    double actuator_tau_s;
    double regularizer_tau_s;
    double margin;
    int mode;
    bool pll_valid;
    bool coefficients_available;
    bool compensation_available;
} excitation_scaling_input_t;

typedef struct
{
    double gain;
    double bounds[EXCITATION_SCALING_CONSTRAINTS];
    double limits[EXCITATION_SCALING_CONSTRAINTS];
} excitation_scaling_output_t;

/*
 * Coefficients and compensated complex coefficients use [c1,c3,c5,c7,c9]
 * ordering, in absolute millimetres and metres respectively. Bounds and limits
 * are ordered as displacement (m), speed (m/s), compensated command (m), and
 * acceleration (m/s^2). The caller must pass mutually consistent compensation
 * and coefficients. Availability and parameter checks are candidate policies
 * beyond the reference chart's gates. No waveform or motor command is generated.
 */
excitation_scaling_status_t excitation_scaling_evaluate(
    const excitation_scaling_input_t *input,
    excitation_scaling_output_t *output);

#endif
