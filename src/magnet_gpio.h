#ifndef MAGNET_GPIO_H
#define MAGNET_GPIO_H

#include <stdint.h>

void Magnet_GpioInit(void);
void Magnet_SetCommandedState(uint8_t on);
uint8_t Magnet_GetCommandedState(void);

#endif
