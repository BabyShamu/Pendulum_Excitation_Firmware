#ifndef AF_VIRTUAL_STEPS_H
#define AF_VIRTUAL_STEPS_H

#include <stdint.h>

/* Diagnostic only: this interface never accesses timers or GPIO. */
typedef struct
{
    uint32_t high_us;
    uint32_t low_us;
    uint32_t dir_setup_us;
    uint32_t dir_hold_us;
    uint32_t min_step_period_us;
    uint32_t max_tick_us;
    uint32_t max_command_age_us;
    uint32_t max_error_steps;
} af_virtual_config_t;

typedef enum
{
    AF_VIRTUAL_OK = 0,
    AF_VIRTUAL_INVALID_CONFIG,
    AF_VIRTUAL_STALE,
    AF_VIRTUAL_TICK_LATE,
    AF_VIRTUAL_POSITION_ERROR,
    AF_VIRTUAL_INVALID_INPUT,
    AF_VIRTUAL_ESTOP
} af_virtual_fault_t;

typedef enum
{
    AF_VIRTUAL_NO_EDGE = 0,
    AF_VIRTUAL_DIR_POSITIVE,
    AF_VIRTUAL_DIR_NEGATIVE,
    AF_VIRTUAL_STEP_RISE,
    AF_VIRTUAL_STEP_FALL
} af_virtual_edge_t;

typedef struct
{
    af_virtual_config_t config;
    int32_t position_steps;
    int8_t direction;
    uint8_t high;
    uint8_t have_rise;
    uint8_t have_fall;
    uint8_t have_tick;
    uint32_t last_rise_us;
    uint32_t last_fall_us;
    uint32_t last_dir_us;
    uint32_t last_tick_us;
    af_virtual_fault_t fault;
} af_virtual_state_t;

int af_virtual_init(af_virtual_state_t *state, const af_virtual_config_t *config,
                    int32_t initial_steps, uint32_t now_us);
af_virtual_edge_t af_virtual_tick(af_virtual_state_t *state, uint32_t now_us,
                                  int32_t desired_steps, uint32_t command_us,
                                  int input_valid);

#endif
