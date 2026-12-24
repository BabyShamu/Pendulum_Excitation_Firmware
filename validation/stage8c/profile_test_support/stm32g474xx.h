#ifndef PROFILE_TEST_STM32G474XX_H
#define PROFILE_TEST_STM32G474XX_H
#include <stdint.h>
typedef struct { uint32_t CYCCNT; } profile_test_dwt_t;
extern profile_test_dwt_t profile_test_dwt;
#define DWT (&profile_test_dwt)
#endif
