#if defined(MAGNET_COMMISSIONING_MODE) && MAGNET_COMMISSIONING_MODE == 1

#include "magnet_gpio.h"
#include "stm32g4xx_hal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define UART_BAUDRATE 115200U
#define COMMAND_BUFFER_SIZE 128U
#define UART_TIMEOUT_MS 1000U
#define MAINTENANCE_ID_MAX 2147483647UL

static UART_HandleTypeDef g_uart;
static char g_commandBuffer[COMMAND_BUFFER_SIZE];
static size_t g_commandLength;
static uint8_t g_discardLine;

static void Error_Handler(void);
static void Uart_Init(void);
static void Uart_Write(const char *text);
static void ProcessLine(char *line);
static void ProcessMaintenanceCommand(char *arguments);
static void PrintHelp(void);
static void PollUart(void);

void SysTick_Handler(void)
{
    HAL_IncTick();
}

int main(void)
{
    HAL_Init();
    Magnet_GpioInit();
    Uart_Init();

    Uart_Write("commissioning: mode=magnet state=off commanded=1\r\n");
    Uart_Write("commissioning warning: stationary electrical test only; no attached or suspended load\r\n");
    Uart_Write("commissioning warning: GPIO state is not guaranteed during hardware reset before firmware initialization\r\n");
    PrintHelp();

    while (1)
    {
        PollUart();
    }
}

static void Uart_Init(void)
{
    GPIO_InitTypeDef gpio = {0};

    __HAL_RCC_GPIOA_CLK_ENABLE();
    gpio.Pin = GPIO_PIN_2 | GPIO_PIN_3;
    gpio.Mode = GPIO_MODE_AF_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    gpio.Alternate = GPIO_AF7_USART2;
    HAL_GPIO_Init(GPIOA, &gpio);

    __HAL_RCC_USART2_CLK_ENABLE();
    g_uart.Instance = USART2;
    g_uart.Init.BaudRate = UART_BAUDRATE;
    g_uart.Init.WordLength = UART_WORDLENGTH_8B;
    g_uart.Init.StopBits = UART_STOPBITS_1;
    g_uart.Init.Parity = UART_PARITY_NONE;
    g_uart.Init.Mode = UART_MODE_TX_RX;
    g_uart.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    g_uart.Init.OverSampling = UART_OVERSAMPLING_16;
    g_uart.Init.OneBitSampling = UART_ONE_BIT_SAMPLE_DISABLE;
    g_uart.AdvancedInit.AdvFeatureInit = UART_ADVFEATURE_NO_INIT;

    if (HAL_UART_Init(&g_uart) != HAL_OK)
    {
        Error_Handler();
    }
}

static void Uart_Write(const char *text)
{
    const uint16_t length = (uint16_t)strlen(text);

    if (HAL_UART_Transmit(&g_uart, (uint8_t *)text, length, UART_TIMEOUT_MS) != HAL_OK)
    {
        Magnet_SetCommandedState(0U);
        Error_Handler();
    }
}

static void ProcessLine(char *line)
{
    while (*line == ' ' || *line == '\t')
    {
        line++;
    }

    size_t length = strlen(line);
    while (length > 0U && (line[length - 1U] == ' ' || line[length - 1U] == '\t'))
    {
        line[--length] = '\0';
    }

    if (length == 0U)
    {
        return;
    }

    if (strcmp(line, "help") == 0)
    {
        PrintHelp();
        return;
    }

    if (strcmp(line, "stop") == 0)
    {
        char response[96];
        Magnet_SetCommandedState(0U);
        snprintf(response, sizeof(response),
                 "stop: type=magnet_off ok=1 state=off commanded=1\r\n");
        Uart_Write(response);
        return;
    }

    if (strncmp(line, "maint", 5U) == 0 &&
        (line[5] == ' ' || line[5] == '\t'))
    {
        ProcessMaintenanceCommand(line + 5U);
        return;
    }

    Uart_Write("command rejected: commissioning mode supports only help, stop, and magnet maintenance\r\n");
}

static void ProcessMaintenanceCommand(char *arguments)
{
    char *idEnd;
    unsigned long requestId = strtoul(arguments, &idEnd, 10);
    char response[128];
    const char *command;
    const char *state;

    if (idEnd == arguments || requestId == 0UL ||
        requestId > MAINTENANCE_ID_MAX ||
        (*idEnd != ' ' && *idEnd != '\t'))
    {
        Uart_Write("maintenance: id=0 type=error ok=0 error=invalid_request\r\n");
        return;
    }

    command = idEnd;
    while (*command == ' ' || *command == '\t')
    {
        command++;
    }

    if (strcmp(command, "magnet_on") == 0)
    {
        Magnet_SetCommandedState(1U);
    }
    else if (strcmp(command, "magnet_off") == 0)
    {
        Magnet_SetCommandedState(0U);
    }
    else if (strcmp(command, "magnet_status") != 0)
    {
        snprintf(response, sizeof(response),
                 "maintenance: id=%lu type=error ok=0 error=unsupported_command\r\n",
                 requestId);
        Uart_Write(response);
        return;
    }

    state = (Magnet_GetCommandedState() != 0U) ? "on" : "off";
    snprintf(response, sizeof(response),
             "maintenance: id=%lu type=%s ok=1 state=%s commanded=1\r\n",
             requestId, command, state);
    Uart_Write(response);
}

static void PrintHelp(void)
{
    Uart_Write("Magnet commissioning commands:\r\n");
    Uart_Write("  maint <id> magnet_on|magnet_off|magnet_status\r\n");
    Uart_Write("  stop - command magnet OFF\r\n");
    Uart_Write("  help\r\n");
}

static void PollUart(void)
{
    uint8_t ch;
    HAL_StatusTypeDef status = HAL_UART_Receive(&g_uart, &ch, 1U, 0U);

    if (status == HAL_TIMEOUT)
    {
        return;
    }
    if (status != HAL_OK)
    {
        Magnet_SetCommandedState(0U);
        Error_Handler();
    }

    if (ch == '\r' || ch == '\n')
    {
        if (g_discardLine == 0U)
        {
            g_commandBuffer[g_commandLength] = '\0';
            ProcessLine(g_commandBuffer);
        }
        g_commandLength = 0U;
        g_discardLine = 0U;
        return;
    }

    if (g_discardLine != 0U)
    {
        return;
    }

    if (g_commandLength + 1U >= sizeof(g_commandBuffer))
    {
        g_commandLength = 0U;
        g_discardLine = 1U;
        Uart_Write("command rejected: line too long\r\n");
        return;
    }

    g_commandBuffer[g_commandLength++] = (char)ch;
}

static void Error_Handler(void)
{
    Magnet_SetCommandedState(0U);
    __disable_irq();
    while (1)
    {
    }
}
#endif
