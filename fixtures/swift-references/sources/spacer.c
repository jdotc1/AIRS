/* Bytes between the code and the data of the second link. Never run. */
__attribute__((used)) void spacer(void) {
    __asm__ volatile(".space 5120");
}
