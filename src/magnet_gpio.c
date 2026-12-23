#if defined(MAGNET_COMMISSIONING_MODE) && MAGNET_COMMISSIONING_MODE == 1

#include "magnet_gpio.h"
#include "stm32g4xx_hal.h"

#define MAGNET_GPIO_PORT GPIOB
#define MAGNET_GPIO_PIN GPIO_PIN_5

static uint8_t g_magnetCommandedState;

void Magnet_GpioInit(void)
{
    GPIO_InitTypeDef gpio = {0};

    __HAL_RCC_GPIOB_CLK_ENABLE();
    HAL_GPIO_WritePin(MAGNET_GPIO_PORT, MAGNET_GPIO_PIN, GPIO_PIN_RESET);

    gpio.Pin = MAGNET_GPIO_PIN;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_PULLDOWN;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(MAGNET_GPIO_PORT, &gpio);

    g_magnetCommandedState = 0U;
}

void Magnet_SetCommandedState(uint8_t on)
{
    g_magnetCommandedState = (on != 0U) ? 1U : 0U;
    HAL_GPIO_WritePin(
        MAGNET_GPIO_PORT,
        MAGNET_GPIO_PIN,
        (g_magnetCommandedState != 0U) ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

uint8_t Magnet_GetCommandedState(void)
{
    return g_magnetCommandedState;
}

#endif
