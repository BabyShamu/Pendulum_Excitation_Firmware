#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define UART_RX_BUF_SIZE 80U
#define UART_RX_RING_SIZE 128U
#define CONTROL_PERIOD_MS 10U
#define USART2 ((void *)1)
#define HAL_UART_STATE_READY 0U
#define HAL_OK 0U
#define TICK_INT_PRIORITY 15U
#define TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC 4U
#define TIM6_TRAJECTORY_OWNER_AF_PHYSICAL 5U
#define RCC_CR_HSION 1U
#define RCC_CR_HSIRDY 2U
#define RCC_CR_PLLON 4U
#define RCC_CR_PLLRDY 8U
#define RCC_CFGR_SW 3U
#define RCC_CFGR_SW_PLL 3U
#define RCC_CFGR_SWS (3U << 2U)
#define RCC_CFGR_SWS_HSI 0U
#define RCC_CFGR_SWS_PLL (3U << 2U)
#define RCC_CFGR_HPRE (15U << 4U)
#define RCC_CFGR_HPRE_DIV2 (8U << 4U)
#define RCC_CFGR_PPRE1 (7U << 8U)
#define RCC_CFGR_PPRE2 (7U << 11U)
#define PWR_CR5_R1MODE 1U
#define PWR_CR1_VOS 3U
#define PWR_CR1_VOS_0 1U
#define PWR_SR2_VOSF 1U
#define FLASH_ACR_LATENCY 15U
#define FLASH_ACR_LATENCY_4WS 4U
#define RCC_PLLCFGR_PLLSRC_HSI 2U
#define RCC_PLLCFGR_PLLM_Pos 4U
#define RCC_PLLCFGR_PLLN_Pos 8U
#define RCC_PLLCFGR_PLLREN (1U << 24U)
#define RCC_CCIPR_USART2SEL (3U << 2U)
#define RCC_CCIPR_USART2SEL_1 (2U << 2U)
#define RCC_CCIPR_I2C1SEL (3U << 12U)
#define RCC_CCIPR_I2C1SEL_1 (2U << 12U)
#define __HAL_RCC_PWR_CLK_ENABLE() ((void)0)
typedef struct { uint32_t CR, CFGR, PLLCFGR, CCIPR; } MockRcc;
typedef struct { uint32_t CR1, CR5, SR2; } MockPwr;
typedef struct { uint32_t ACR; } MockFlash;
typedef struct { uint32_t CPACR; } MockScb;
static MockRcc rcc;
static MockPwr pwr;
static MockFlash flash;
static MockScb scb;
#define RCC (&rcc)
#define PWR (&pwr)
#define FLASH (&flash)
#define SCB (&scb)
static uint32_t SystemCoreClock;
static unsigned clockWaitCount, clockFailAt, tickCalls, tickStatus;
static uint8_t ClockWait(volatile uint32_t *reg, uint32_t mask, uint32_t value)
{
    if (++clockWaitCount == clockFailAt)
        return 0U;
    *reg = (*reg & ~mask) | value;
    return 1U;
}
static void SystemCoreClockUpdate(void) { SystemCoreClock = 160000000U; }
static unsigned HAL_InitTick(unsigned priority)
{
    assert(priority == TICK_INT_PRIORITY);
    ++tickCalls;
    return tickStatus;
}
typedef struct { uint16_t counter; } DMA_HandleTypeDef;
typedef struct { void *Instance; DMA_HandleTypeDef *hdmarx; uint8_t RxState; } UART_HandleTypeDef;
#define __HAL_DMA_GET_COUNTER(dma) ((dma)->counter)
#define __get_PRIMASK() 0U
#define __disable_irq() ((void)0)
#define __enable_irq() ((void)0)

static uint8_t g_uartDmaRxBuf[64], g_rxLineTooLong, g_lastRxWasCr;
static uint8_t g_uartDiscardLine, g_suppressPromptOnce, g_recording, g_parametricTestRunning;
static uint8_t g_virtualDiagnosticSession, g_virtualDiagnosticLive;
static uint32_t g_tim6TrajectoryOwner;
static uint8_t af_active, af_foreground_allowed = 1U;
static uint8_t g_sineRunning, g_parametricRunning, g_arv2Running;
static uint8_t g_parametricClosedLoopRunning, g_phaseTrackedSineRunning, g_parametricV2Enabled;
static uint16_t g_uartDmaRxPosition;
static volatile uint8_t g_uartRxRing[UART_RX_RING_SIZE], g_uartRxOverflow;
static volatile uint16_t g_uartRxHead, g_uartRxTail;
static volatile uint32_t g_uartRxOverflowCount;
static volatile uint32_t g_uartErrors;
static char g_rxBuf[UART_RX_BUF_SIZE], received[UART_RX_BUF_SIZE], uartOutput[200];
static uint32_t g_rxIdx, g_accelHzPerSec, g_currentHz, g_targetHz, commands;
static void UartPrint(const char *text) { snprintf(uartOutput, sizeof(uartOutput), "%s", text); }
static uint8_t PracticalAfIsActive(void) { return af_active; }
static uint8_t PracticalAfForegroundAllowed(void) { return af_foreground_allowed; }
static void Error_Handler(void) { assert(0); }
static uint8_t HAL_UARTEx_ReceiveToIdle_DMA(UART_HandleTypeDef *uart, uint8_t *buffer, size_t size)
{
    assert(buffer == g_uartDmaRxBuf && size == sizeof(g_uartDmaRxBuf));
    uart->hdmarx->counter = (uint16_t)size;
    return HAL_OK;
}
static uint8_t ClosedLoopActuatorIsActive(void) { return 0U; }
static void ProcessLine(char *line)
{
    ++commands;
    snprintf(received, sizeof(received), "%s", line);
    if (strncmp(line, "parametric ar1 ", 15U) == 0)
        g_arv2Running = 1U;
    else if (strcmp(line, "parametric stop") == 0)
        g_arv2Running = 0U;
    else if (strcmp(line, "af start") == 0)
        af_active = 1U;
}

#include "stage92a_actual.inc"

static DMA_HandleTypeDef dma = {64U};
static UART_HandleTypeDef uart = {USART2, &dma, HAL_UART_STATE_READY};
static uint16_t write_position;

static void receive(const char *data, size_t count)
{
    for (size_t i = 0U; i < count; ++i)
    {
        g_uartDmaRxBuf[write_position] = (uint8_t)data[i];
        write_position = (uint16_t)((write_position + 1U) % sizeof(g_uartDmaRxBuf));
        dma.counter = (uint16_t)(sizeof(g_uartDmaRxBuf) - write_position);
        if (write_position == 0U || write_position == 32U)
            HAL_UARTEx_RxEventCallback(&uart, write_position ? 32U : 64U);
    }
    HAL_UARTEx_RxEventCallback(&uart, write_position);
}

int main(void)
{
    char timestamp[21];
    uint32_t last = 0U;
    char startRequest[] = "req 42 parametric ar1 3 4";
    char stopRequest[] = "req 43 parametric stop";
    assert(ProcessControllerRequest(startRequest) == 1U);
    assert(strstr(uartOutput, "id=42 type=controller_start ok=1 mode=ar1") != NULL);
    assert(ProcessControllerRequest(stopRequest) == 1U);
    assert(strstr(uartOutput, "id=43 type=controller_stop ok=1 mode=stop") != NULL);
    commands = 0U;
    scb.CPACR = 0xFU << 20U;
    assert(ClockInit160() == 1U && tickCalls == 1U);
    assert(rcc.PLLCFGR == (RCC_PLLCFGR_PLLSRC_HSI | (3U << RCC_PLLCFGR_PLLM_Pos) |
                           (80U << RCC_PLLCFGR_PLLN_Pos) | RCC_PLLCFGR_PLLREN));
    assert((flash.ACR & FLASH_ACR_LATENCY) == FLASH_ACR_LATENCY_4WS);
    assert((rcc.CCIPR & (RCC_CCIPR_USART2SEL | RCC_CCIPR_I2C1SEL)) ==
           (RCC_CCIPR_USART2SEL_1 | RCC_CCIPR_I2C1SEL_1));
    memset(&rcc, 0, sizeof(rcc));
    clockWaitCount = 0U;
    clockFailAt = 3U;
    assert(ClockInit160() == 0U);
    memset(&rcc, 0, sizeof(rcc));
    clockWaitCount = 0U;
    clockFailAt = 0U;
    scb.CPACR = 0U;
    assert(ClockInit160() == 0U);
    memset(&rcc, 0, sizeof(rcc));
    clockWaitCount = 0U;
    scb.CPACR = 0xFU << 20U;
    tickStatus = 1U;
    assert(ClockInit160() == 0U);

    FormatUint64Decimal(0U, timestamp);
    assert(strcmp(timestamp, "0") == 0);
    FormatUint64Decimal(UINT64_MAX, timestamp);
    assert(strcmp(timestamp, "18446744073709551615") == 0);
    FormatUint64Decimal(4294967296ULL, timestamp);
    assert(strcmp(timestamp, "4294967296") == 0);

    receive("af target 40\r\n", 14U);
    HAL_UARTEx_RxEventCallback(&uart, 32U);
    PollUart();
    assert(commands == 1U && strcmp(received, "af target 40") == 0);
    for (unsigned i = 0U; i < 10U; ++i)
    {
        receive("af stroke 7.5\r\n", 15U);
        PollUart();
    }
    assert(commands == 11U && strcmp(received, "af stroke 7.5") == 0);

    for (unsigned i = 0U; i < 140U; ++i)
        receive("x", 1U);
    assert(g_uartRxOverflow != 0U);
    PollUart();
    receive("discarded\r\n", 11U);
    PollUart();
    assert(commands == 11U);
    receive("af shadow 1\r\n", 13U);
    PollUart();
    assert(commands == 12U && strcmp(received, "af shadow 1") == 0);
    receive("incomplete", 10U);
    PollUart();
    HAL_UART_ErrorCallback(&uart);
    assert(g_uartErrors == 1U && g_uartRxOverflow != 0U);
    write_position = 0U;
    PollUart();
    receive("discard\r\n", 9U);
    PollUart();
    receive("af stop\r\n", 9U);
    PollUart();
    assert(commands == 13U && strcmp(received, "af stop") == 0);
    af_active = 1U;
    assert(PracticalAfCommandAllowed("AF status", 9U));
    assert(PracticalAfCommandAllowed("stop", 4U));
    assert(PracticalAfCommandAllowed("STOP", 4U));
    assert(!PracticalAfCommandAllowed("stops", 5U));
    assert(!PracticalAfCommandAllowed("req 1 sine", 10U));
    assert(!PracticalAfCommandAllowed("a", 1U));
    af_foreground_allowed = 0U;
    receive("af status\r\n", 11U);
    PollUart();
    assert(commands == 13U);
    af_foreground_allowed = 1U;
    for (unsigned i = 0U; i < 10U; ++i)
        PollUart();
    assert(commands == 14U && strcmp(received, "af status") == 0);
    PollUart();
    af_active = 0U;
    receive("af start\r\naf diag\r\n", 19U);
    PollUart();
    assert(af_active && commands == 15U && strcmp(received, "af start") == 0);
    for (unsigned i = 0U; i < 10U; ++i)
        PollUart();
    assert(commands == 16U && strcmp(received, "af diag") == 0);

    g_accelHzPerSec = 900U;
    g_currentHz = 50U;
    g_targetHz = 100U;
    UpdateSpeedRamp(9U, &last);
    assert(g_currentHz == 50U);
    UpdateSpeedRamp(10U, &last);
    assert(g_currentHz == 59U);
    UpdateSpeedRamp(35U, &last);
    assert(g_currentHz == 68U && last == 35U);
    g_targetHz = 50U;
    UpdateSpeedRamp(60U, &last);
    assert(g_currentHz == 59U);
    UpdateSpeedRamp(70U, &last);
    assert(g_currentHz == 50U);
    last = UINT32_MAX - 4U;
    g_targetHz = 100U;
    UpdateSpeedRamp(5U, &last);
    assert(g_currentHz == 59U && last == 5U);
    return 0;
}
