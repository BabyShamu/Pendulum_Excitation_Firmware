#ifndef ACTUATOR_COMPENSATION_H
#define ACTUATOR_COMPENSATION_H

#include <stdbool.h>

#define ACTUATOR_COMPENSATION_HARMONICS 5U
#define ACTUATOR_COMPENSATION_REFERENCE_TAU_A_S 0.02
#define ACTUATOR_COMPENSATION_REFERENCE_TAU_R_S 0.0001

typedef enum
{
    ACTUATOR_COMPENSATION_OK,
    ACTUATOR_COMPENSATION_PLL_INVALID,
    ACTUATOR_COMPENSATION_INVALID_FREQUENCY,
    ACTUATOR_COMPENSATION_INVALID_MODE,
    ACTUATOR_COMPENSATION_INVALID_STROKE,
    ACTUATOR_COMPENSATION_COEFFICIENTS_UNAVAILABLE,
    ACTUATOR_COMPENSATION_INVALID_COEFFICIENTS,
    ACTUATOR_COMPENSATION_INVALID_PARAMETERS,
    ACTUATOR_COMPENSATION_NUMERICAL_OVERFLOW,
    ACTUATOR_COMPENSATION_INVALID_ARGUMENT
} actuator_compensation_status_t;

typedef struct
{
    double coefficients_mm[ACTUATOR_COMPENSATION_HARMONICS];
    double frequency_rad_s;
    double stroke_mm;
    double actuator_tau_s;
    double regularizer_tau_s;
    int mode;
    bool pll_valid;
    bool coefficients_available;
} actuator_compensation_input_t;

typedef struct
{
    double real_m;
    double imag_m;
} actuator_compensation_complex_t;

typedef struct
{
    actuator_compensation_complex_t coefficients_m[ACTUATOR_COMPENSATION_HARMONICS];
} actuator_compensation_output_t;

/*
 * Inputs are signed absolute coefficients [c1,c3,c5,c7,c9] in millimetres,
 * pendulum frequency in rad/s, stroke in millimetres, and time constants in
 * seconds. Outputs are complex compensated coefficients in metres with the
 * same ordering. No scaling, waveform generation, or actuator command occurs.
 * The availability, finite-coefficient, positive-time-constant and overflow
 * checks are candidate policies beyond the reference chart's input gates.
 */
actuator_compensation_status_t actuator_compensation_evaluate(
    const actuator_compensation_input_t *input,
    actuator_compensation_output_t *output);

#endif
