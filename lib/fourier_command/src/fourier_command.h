#ifndef FOURIER_COMMAND_H
#define FOURIER_COMMAND_H

#include <stdbool.h>

#define FOURIER_COMMAND_HARMONICS 5U

typedef enum
{
    FOURIER_COMMAND_OK,
    FOURIER_COMMAND_INVALID_MODE,
    FOURIER_COMMAND_DISABLED_STROKE,
    FOURIER_COMMAND_PLL_INVALID,
    FOURIER_COMMAND_INVALID_ESTIMATE,
    FOURIER_COMMAND_INPUT_UNAVAILABLE,
    FOURIER_COMMAND_INVALID_INPUT,
    FOURIER_COMMAND_NUMERICAL_OVERFLOW,
    FOURIER_COMMAND_INVALID_ARGUMENT
} fourier_command_status_t;

typedef struct
{
    float real_m[FOURIER_COMMAND_HARMONICS];
    float imag_m[FOURIER_COMMAND_HARMONICS];
    float amplitude_rad;
    float phase_rad;
    float frequency_rad_s;
    float elapsed_s;
    float excitation_gain;
    float stroke_mm;
    float ramp_time_s;
    int mode;
    bool pll_valid;
    bool coefficients_available;
    bool gain_available;
} fourier_command_input_t;

typedef struct
{
    float raw_m;
    float ramp;
} fourier_command_output_t;

/*
 * Disconnected mathematical output, not an approved physical command.
 * The complex coefficients are metres in [1,3,5,7,9] harmonic order.
 * Phase is the unwrapped pendulum phase in radians, not excitation phase.
 * Availability, finite auxiliary inputs and positive ramp time are candidate
 * policies beyond the chart gates. The caller owns input coherence and timing.
 */
fourier_command_status_t fourier_command_evaluate(
    const fourier_command_input_t *input,
    fourier_command_output_t *output);

#endif
