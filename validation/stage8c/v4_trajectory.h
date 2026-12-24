#ifndef V4_TRAJECTORY_H
#define V4_TRAJECTORY_H

#include <stdint.h>

/* Experimental, disconnected command model. This is not a motor safety system. */
typedef struct {
    double min_position_mm;
    double max_position_mm;
    double max_velocity_mm_s;
    double max_acceleration_mm_s2;
    double period_s;
} v4_limits_t;

typedef struct {
    double duration_s;
    double position_mm;
    double velocity_mm_s;
    double acceleration_mm_s2;
} v4_segment_t;

typedef struct {
    v4_limits_t limits;
    double position_mm;
    double velocity_mm_s;
    uint32_t fault;
} v4_trajectory_t;

typedef struct {
    v4_segment_t segments[4];
    uint32_t count;
    double position_mm;
    double velocity_mm_s;
    uint32_t fault;
} v4_output_t;

enum {
    V4_FAULT_NONE = 0,
    V4_FAULT_INVALID_SENSOR = 1,
    V4_FAULT_STALE_COMMAND = 2,
    V4_FAULT_DEADLINE = 3,
    V4_FAULT_INVALID_COMMAND = 4,
    V4_FAULT_NUMERIC = 5
};

int v4_init(v4_trajectory_t *state, const v4_limits_t *limits, double position_mm);
int v4_step(v4_trajectory_t *state, double target_mm, int sensor_valid,
            int command_fresh, int deadline_met, v4_output_t *output);

#endif
