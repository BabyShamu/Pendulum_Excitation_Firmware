#include "af_virtual_plan.h"

#include <math.h>
#include <stddef.h>

int af_virtual_prepare_plan(v4_trajectory_t *trajectory, double target_mm,
                            uint32_t start_us, uint32_t measurement_us,
                            uint32_t index, af_virtual_plan_t *plan)
{
    v4_output_t output;
    uint32_t i;
    if (trajectory == NULL || plan == NULL ||
        v4_step(trajectory, target_mm, 1, 1, 1, &output) != 0 ||
        output.fault != V4_FAULT_NONE || output.count == 0U || output.count > 4U)
        return 1;
    plan->start_us = start_us;
    plan->measurement_us = measurement_us;
    plan->index = index;
    plan->count = output.count;
    plan->target_mm = (float)target_mm;
    for (i = 0U; i < output.count; i++)
    {
        plan->segments[i].duration_s = (float)output.segments[i].duration_s;
        plan->segments[i].position_mm = (float)output.segments[i].position_mm;
        plan->segments[i].velocity_mm_s = (float)output.segments[i].velocity_mm_s;
        plan->segments[i].acceleration_mm_s2 = (float)output.segments[i].acceleration_mm_s2;
    }
    return 0;
}

int af_virtual_evaluate_plan(const volatile af_virtual_plan_t *plan,
                             uint32_t now_us, float *position_mm,
                             float *velocity_mm_s, float *acceleration_mm_s2)
{
    float elapsed;
    uint32_t i;
    if (plan == NULL || position_mm == NULL || velocity_mm_s == NULL ||
        acceleration_mm_s2 == NULL || now_us - plan->start_us >= 5000U ||
        plan->count == 0U || plan->count > 4U)
        return 1;
    elapsed = (float)(now_us - plan->start_us) * 0.000001f;
    for (i = 0U; i < plan->count; i++)
    {
        float duration = plan->segments[i].duration_s;
        if (elapsed < duration || i + 1U == plan->count)
        {
            float position = plan->segments[i].position_mm;
            float velocity = plan->segments[i].velocity_mm_s;
            float acceleration = plan->segments[i].acceleration_mm_s2;
            *position_mm = position + velocity * elapsed +
                           0.5f * acceleration * elapsed * elapsed;
            *velocity_mm_s = velocity + acceleration * elapsed;
            *acceleration_mm_s2 = acceleration;
            return isfinite(*position_mm) && isfinite(*velocity_mm_s) &&
                   isfinite(*acceleration_mm_s2) ? 0 : 1;
        }
        elapsed -= duration;
    }
    return 1;
}
