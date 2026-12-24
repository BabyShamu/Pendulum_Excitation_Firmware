#include "stm32g474xx.h"
#include <stdint.h>

#define FAULT_UART_POLL_LIMIT 3000000U

static uint64_t fault_stack[128] __attribute__((used, aligned(8)));
volatile uint32_t benchmark_fault_code;
volatile uint32_t benchmark_fault_cfsr;
volatile uint32_t benchmark_fault_hfsr;

__attribute__((used, noinline, noreturn))
static void fault_report(uint32_t code)
{
    const char prefix[] = "FAULT,";
    benchmark_fault_code = code;
    benchmark_fault_cfsr = SCB->CFSR;
    benchmark_fault_hfsr = SCB->HFSR;
    if ((RCC->APB1ENR1 & RCC_APB1ENR1_USART2EN) != 0U &&
        (USART2->CR1 & (USART_CR1_UE | USART_CR1_TE)) == (USART_CR1_UE | USART_CR1_TE)) {
        for (unsigned i = 0U; i < sizeof(prefix) - 1U; ++i) {
            uint32_t count = FAULT_UART_POLL_LIMIT;
            while ((USART2->ISR & USART_ISR_TXE_TXFNF) == 0U && count != 0U) --count;
            if (count == 0U) goto halt;
            USART2->TDR = (uint8_t)prefix[i];
        }
        const char suffix[] = {(char)('0' + code), '\r', '\n'};
        for (unsigned i = 0U; i < sizeof(suffix); ++i) {
            uint32_t count = FAULT_UART_POLL_LIMIT;
            while ((USART2->ISR & USART_ISR_TXE_TXFNF) == 0U && count != 0U) --count;
            if (count == 0U) goto halt;
            USART2->TDR = (uint8_t)suffix[i];
        }
        uint32_t count = FAULT_UART_POLL_LIMIT;
        while ((USART2->ISR & USART_ISR_TC) == 0U && count != 0U) --count;
    }
halt:
    for (;;) { __WFI(); }
}

#define FAULT_HANDLER(name, code)                         \
    __attribute__((naked, noreturn)) void name(void)      \
    {                                                     \
        __asm volatile(                                   \
            "ldr r0, =fault_stack + 1024\n"               \
            "msr msp, r0\n"                               \
            "movs r0, #" #code "\n"                       \
            "b fault_report\n");                          \
    }

FAULT_HANDLER(HardFault_Handler, 1)
FAULT_HANDLER(MemManage_Handler, 2)
FAULT_HANDLER(BusFault_Handler, 3)
FAULT_HANDLER(UsageFault_Handler, 4)
