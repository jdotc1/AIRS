/* A C library with no Swift content at all. Compiled only, never run. */
#include <stddef.h>

struct record {
    int identifier;
    const char *label;
};

static const struct record records[] = {{1, "first"}, {2, "second"}};

const char *record_label(int identifier) {
    for (size_t index = 0; index < sizeof records / sizeof records[0]; index++) {
        if (records[index].identifier == identifier) {
            return records[index].label;
        }
    }
    return NULL;
}
