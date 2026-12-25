#ifndef AF_VIRTUAL_PLAN_H
#define AF_VIRTUAL_PLAN_H

#include "v4_trajectory.h"

#include <stdint.h>

typedef struct
{
    float duration_s;
    float position_mm;
    float velocity_mm_s;
    float acceleration_mm_s2;
} af_virtual_segment_t;

typedef struct
{
    uint32_t start_us;
    uint32_t measurement_us;
    uint32_t index;
    uint32_t count;
    float target_mm;
    af_virtual_segment_t segments[4];
} af_virtual_plan_t;

int af_virtual_prepare_plan(v4_trajectory_t *trajectory, double target_mm,
                            uint32_t start_us, uint32_t measurement_us,
                            uint32_t index, af_virtual_plan_t *plan);
int af_virtual_evaluate_plan(const volatile af_virtual_plan_t *plan,
                             uint32_t now_us, float *position_mm,
                             float *velocity_mm_s, float *acceleration_mm_s2);

#endif
