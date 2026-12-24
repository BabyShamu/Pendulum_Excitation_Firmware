#include <stddef.h>
#include "offline_pipeline.h"

size_t stroke_governor_offset(void)
{
    return offsetof(offline_state_t, governor);
}
