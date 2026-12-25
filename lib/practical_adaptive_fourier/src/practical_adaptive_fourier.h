#ifndef PRACTICAL_ADAPTIVE_FOURIER_H
#define PRACTICAL_ADAPTIVE_FOURIER_H

#include "adaptive_pll.h"
#include "diag_pll_integration.h"
#include "amplitude_regulator.h"
#include "low_amplitude_protection.h"

#include <stdbool.h>
#include <stdint.h>

#define PRACTICAL_ADAPTIVE_FOURIER_PERIOD_US 5000U

typedef enum
{
    PRACTICAL_AF_IDLE = 0,
    PRACTICAL_AF_WAITING_FOR_MOTION = 1,
    PRACTICAL_AF_ACQUIRING_PLL = 2,
    PRACTICAL_AF_READY = 3,
    PRACTICAL_AF_ARMED_SHADOW = 4,
    PRACTICAL_AF_NORMAL_TERMINATION = 5,
    PRACTICAL_AF_INHIBITED = 6,
    PRACTICAL_AF_FAULTED = 7
} practical_af_lifecycle_t;

typedef struct
{
    int mode;
    double target_deg;
    float stroke_mm;
    uint32_t duration_ms;
    bool regulator_enabled;
    bool protection_enabled;
    bool shadow_mode;
    float kp;
    float ki;
    float motor_speed_limit_rad_s;
    float motor_acceleration_limit_m_s2;
    float pulley_radius_mm;
    float margin;
} practical_af_config_t;

typedef struct
{
    diag_pll_state_t pll;
    amplitude_regulator_state_t regulator;
    low_amplitude_state_t protection;
    practical_af_config_t config;
    volatile practical_af_lifecycle_t lifecycle;
    bool lut_ready;
    bool motion_authorized;
    bool protection_stop;
    bool measurement_valid;
    bool pll_valid;
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint64_t scheduled_time_us;
    uint32_t start_ms;
    uint32_t missed_deadlines;
    uint32_t sensor_rejections;
    uint32_t prearm_read_failures;
    uint32_t prearm_failure_streak;
    uint32_t prearm_read_recoveries;
    uint32_t prearm_relocks;
    uint32_t prearm_limit_faults;
    bool prearm_relocking;
    uint32_t controller_errors;
    uint32_t timing_rejections;
    uint32_t valid_pll_samples;
    volatile adaptive_pll_input_status_t fault_status;
    double phase_rad;
    double frequency_rad_s;
    double amplitude_rad;
    float scaling;
    float rho;
    float raw_fourier_m;
    float motion_authorized_m;
} practical_af_state_t;

typedef struct
{
    float theta_rad;
    bool theta_valid;
    bool sensor_read_succeeded;
    bool measurement_fresh;
    bool zero_reference_valid;
    bool timing_accepted;
    uint64_t measured_time_us;
    uint64_t scheduled_time_us;
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint32_t now_ms;
    /* Explicit opt-in for a failed AS5600 transaction, never a bad angle. */
    bool transport_failure;
} practical_af_sample_t;

typedef struct
{
    bool controller_updated;
    bool pll_valid;
    bool protection_stop;
    bool motion_authorized;
    float raw_fourier_m;
    float motion_authorized_m;
    practical_af_lifecycle_t lifecycle;
} practical_af_output_t;

int practical_af_init(practical_af_state_t *state);
int practical_af_reset(practical_af_state_t *state);
int practical_af_start(practical_af_state_t *state, uint32_t now_ms);
int practical_af_arm_shadow(practical_af_state_t *state, uint32_t now_ms);
void practical_af_stop(practical_af_state_t *state);
int practical_af_rearm(practical_af_state_t *state);
void practical_af_fault(practical_af_state_t *state, adaptive_pll_input_status_t reason);
int practical_af_set_config(practical_af_state_t *state,
                            const practical_af_config_t *config);
int practical_af_set_shadow_mode(practical_af_state_t *state, bool enabled);
practical_af_output_t practical_af_step(practical_af_state_t *state,
                                        const practical_af_sample_t *sample);

#endif
