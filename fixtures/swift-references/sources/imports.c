/* Pointers into an imported array: binds with an addend, small and larger than eight bits hold, and a
   weak import. Never run. */
extern int table[];
extern int optional_value __attribute__((weak_import));
int *const first = &table[0];
int *const third = &table[3];
int *const far = &table[100];
int *const maybe = &optional_value;
