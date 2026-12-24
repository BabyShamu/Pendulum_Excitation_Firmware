#ifndef FOURIER_SCHEDULER_H
#define FOURIER_SCHEDULER_H

#include <stdbool.h>

typedef enum
{
    FOURIER_SCHEDULER_OK,
    FOURIER_SCHEDULER_AMPLITUDE_CLAMPED,
    FOURIER_SCHEDULER_AMPLITUDE_UNAVAILABLE,
    FOURIER_SCHEDULER_INVALID_AMPLITUDE,
    FOURIER_SCHEDULER_INVALID_STROKE,
    FOURIER_SCHEDULER_ZERO_STROKE,
    FOURIER_SCHEDULER_INVALID_MODE,
    FOURIER_SCHEDULER_INVALID_OUTPUT
} fourier_scheduler_status_t;

typedef struct
{
    double coefficients_mm[5];
    bool amplitude_clamped;
} fourier_scheduler_output_t;

/*
 * amplitude_rad is estimated fundamental pendulum amplitude in radians;
 * stroke_mm is the excitation-amplitude parameter in millimetres. Modes 3
 * and 5 select LP3 and LP5. Output order is c1, c3, c5, c7, c9, in
 * absolute physical millimetres. The chart has no availability input:
 * amplitude_available=false is a separate firmware-facing candidate policy.
 * The reference chart returns zero coefficients for rejected inputs; status
 * makes the reason explicit. NULL output returns INVALID_OUTPUT.
 */
fourier_scheduler_status_t fourier_scheduler_evaluate(
    double amplitude_rad,
    bool amplitude_available,
    double stroke_mm,
    int mode,
    fourier_scheduler_output_t *output);

#endif
