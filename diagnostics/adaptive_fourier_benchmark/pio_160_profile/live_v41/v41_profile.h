#ifndef V41_PROFILE_H
#define V41_PROFILE_H
#include <stdbool.h>
#include <stdint.h>

enum {
    V41_PLL_ADAPTER, V41_PLL_BRIDGE, V41_SCHEDULER, V41_COMPENSATION,
    V41_SCALING, V41_REGULATOR, V41_WAVEFORM, V41_PROTECTION, V41_COMPONENT_COUNT
};
typedef struct { uint64_t sum; uint32_t maximum, count; } v41_component_stats_t;
int v41_scaling_table_init(void);
void v41_profile_reset(void);
void v41_profile_enable(bool enabled);
const v41_component_stats_t *v41_profile_get(unsigned index);
#endif
